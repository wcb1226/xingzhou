"""Source-backed HR concepts. The raw index never confers read permission."""
from collections import defaultdict
import re
import unicodedata
from .store import digest


def normal(text):
    return " ".join(unicodedata.normalize("NFKC",text or "").casefold().split())


SCHEMA=1
# Business roles describe what to distinguish, not which words to search for.
ROLES={"部门","岗位","编制","预算","招聘申请","审批","入职批次","材料","培训班","席位","业务场景",
       "地点","渠道","制度","适用条件","例外","方法","流程","事项","对象类别","交付物","岗位类别","人员类型"}


def assertions(text):
    """Only parse an explicit, grounded relation. Never infer employment from an alias."""
    for line in re.split(r"[\n；;]",text or ""):
        parts=[v.strip() for v in line.strip().strip("|").split("|")]
        if (len(parts)==5 and parts[0] in ROLES and parts[3] in ROLES and
            all(0<len(p)<=64 for p in parts) and len(parts[2])<=16):
            yield tuple(parts)


def claims(row):
    for cid,entries in row.get("assertions",{}).items():
        if cid not in row.get("chunks",{}):
            continue
        for i,(role,left,rel,kind,right) in enumerate(entries):
            yield dict(schema=SCHEMA,chunk=cid,slot=i,subject_type=role,subject=left,
                       predicate=rel,object_type=kind,object=right,
                       source_kind=row["kind"],effective=row["effective"])


def definitions(row):
    c=row.get("conditions") or {}
    # Stable within a resource across a rename. Lexical similarity is not identity.
    for role,field in (("activity","scenario"),("population","applies_to"),("action","method"),
                       ("condition","limit"),("exception","exceptions")):
        name=c.get(field)
        if not isinstance(name,str) or len(name)>=180 or not name.strip():
            continue
        variants=[name]
        if role=="activity":
            variants.extend(re.split(r"[；;\n｜|]",c.get("aliases") or ""))
            for alt in re.findall(r"[（(](?:又称|简称|俗称|也叫)[「“]?([^）)」”]+)",name):
                variants.append(alt)
        yield role,digest([row["resource"],role]),name,tuple(dict.fromkeys(
            v.strip() for v in variants if len(normal(v))>=2))


def sections(row,chunk,text,found):
    for _,_,_,terms in definitions(row):
        for term in terms:
            if term in text:
                found.setdefault(term,chunk)


def topic(org,row):
    # A non-authoritative join hint for Neo4j, never a business key.
    return next((digest([org,role,normal(name)]) for role,_,name,_ in definitions(row)
                 if role=="activity"),None)


def inline_terms(text):
    """Index explicit parenthetical names, never silently equate two legal identities."""
    for m in re.finditer(r"([^\s，。；：！？()（）|、]{2,40})[（(](?:又称|简称|俗称|也叫|以下简称)[：: ]*[「“‘\"]?([^）)「”’\"，。；\n|]{2,32})[」”’\"]?[）)]",text):
        yield m[1],m[2]


class Vocabulary(dict):
    """Part of the version catalog. No answers, member decisions or external I/O."""
    def __init__(self,terms,rows):
        super().__init__(terms)
        self.prefix=defaultdict(list)
        self.pivots=defaultdict(set)
        self.related=defaultdict(dict)
        for word,entries in terms.items():
            self.prefix[word[:2]].append(word)
            for key,cid,role,_,name,term in entries:
                if role not in ROLES and role not in ("activity","action","alias"):
                    continue
                # Names anchor to an actual chunk. Punctuation and quantities are significant.
                label="场景" if role in ("activity","alias","业务场景") else "方法" if role=="action" else role
                for token in {normal(name),normal(term)}:
                    if len(token)<2:
                        continue
                    pivot=(label,token)
                    self.pivots[key].add(pivot)
                    self.related[pivot].setdefault(key,cid)
        for k,r in rows.items():
            if r["state"]=="active":
                for edge in r.get("links",()):
                    if edge["type"]!="REPLACES":
                        self.pivots[k].add(("依据",edge["key"]))

    def match(self,q,entity):
        prefixes=dict.fromkeys([q[i:i+2] for i in range(len(q))]+list(q)+[entity[:2]])
        for prefix in prefixes:
            for word in self.prefix.get(prefix,()):
                if word==entity or word in q:
                    yield word,self[word]

    def associations(self,rows,seeds,kind,page,size):
        """One expansion of matched sources. Never bridge through an inaccessible source."""
        found={}
        start=(page-1)*size
        explored=set()
        for k in seeds:
            for pivot in sorted(self.pivots.get(k,())):
                if pivot in explored:
                    continue
                explored.add(pivot)
                label,word=pivot
                if label=="依据":
                    pairs=[(word,rows[word]["order"][0])] if word in rows else []
                else:
                    pairs=self.related[pivot].items()
                for key,cid in pairs:
                    if key in seeds or key in found or key not in rows:
                        continue
                    r=rows[key]
                    if kind and r["kind"]!=kind:
                        continue
                    if len(found)==start+size:
                        return list(found.values())[start:],True
                    found[key]=(r,cid,k,label)
        return list(found.values())[start:],False


def index(rows):
    result=defaultdict(list)
    for key,r in rows.items():
        if r["state"]!="active" or not r.get("order"):
            continue
        for cid,pairs in r.get("inline_terms",{}).items():
            if cid in r["chunks"]:
                for name,alias in pairs:
                    for term in (name,alias):
                        result[normal(term)].append((key,cid,"alias",digest([key,cid,name]),name,term))
        for claim in claims(r):
            cid=claim["chunk"]
            for side in ("subject","object"):
                role=claim[side+"_type"]
                name=claim[side]
                ident=digest([r["resource"],"statement",r["order"].index(cid),claim["slot"],side,role])
                result[normal(name)].append((key,cid,role,ident,name,name))
        for role,concept,name,terms in definitions(r):
            for term in terms:
                cid=r.get("term_sections",{}).get(term)
                if not cid and "term_sections" not in r and len(r["order"])==1 and r.get("original"):
                    cid=r["order"][0]
                if cid in r["chunks"]:
                    result[normal(term)].append((key,cid,role,concept,name,term))
    return Vocabulary(result,rows)


def lookup(index,rows,args,shown=()):
    # Use the original query, including negation. Return all possible readings, paged.
    q=normal(args.get("query",""))
    entity=normal(args.get("entity",""))
    matches={}
    fields={}
    for word,entries in (index.match(q,entity) if isinstance(index,Vocabulary) else index.items()):
        if word!=entity and word not in q:
            continue
        for key,cid,role,concept,name,term in entries:
            row=rows.get(key)
            if row and (not args.get("kind") or args["kind"]==row["kind"]):
                alternative=term!=name
                bucket=matches if alternative or role in ROLES else fields
                relation=("业务关系中的对象，核对原文" if role in ROLES else
                          "问法线索" if alternative and term.endswith(("？","?")) else
                          "来源中的叫法，须核对场景" if alternative else "字段匹配")
                bucket.setdefault((concept,cid),(row,cid,dict(concept=concept[:20],role=role,
                    name=name,term=term,scene=row.get("conditions",{}).get("scenario"),claim=relation)))
    size=args.get("page_size",30)
    start=(args.get("page",1)-1)*size
    pool=[*matches.values(),*fields.values()]
    return [(r,c,d) for r,c,d in pool[start:start+size] if
            (r["id"],c) not in shown or d["claim"]!="字段匹配"],len(pool)>start+size


def endpoints(row):
    """Hash only typed names. No private properties or text move to Neo4j."""
    return {digest([c[side+"_type"],normal(c[side])]) for c in claims(row)
            for side in ("subject","object")}


def synthesis(live,handles):
    """An ephemeral common statement cannot outlive any of its supports."""
    from .insight import transfer,variation
    pool=defaultdict(dict)
    for key,ref in handles.items():
        r=live[key]
        action=transfer(r)
        if action and not any(e["type"]!="REPLACES" for e in r["links"]):
            pool[action[0]][r["resource"]]=(r,ref)
    summaries=[]
    for method,sources in pool.items():
        if len(sources)<2:
            continue
        branches=defaultdict(list)
        for r,ref in sources.values():
            branches[variation(r)].append(ref)
        summaries.append(dict(common_action=method,
          status="独立来源的共同表述，不能当作独立实践数或成功证明",
          branches=[dict(evidence=s) for s in branches.values()],
          check="条件不同，请分别核对" if len(branches)>1 else "核对各自实际结果"))
    return summaries
