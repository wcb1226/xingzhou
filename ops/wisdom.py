"""Provision an empty, isolated WeKnora library. No model registration, permissions or data import."""
from organization.store import check


def library(owner, name, embedding, *, local_generation=None, keywords=False,
            tags=(), graph=False, wiki=False, questions=False):
    # Caller supplies already registered model IDs. Generation stays off without a verified local route.
    cfg=dict(name=name,type="document",embedding_model_id=embedding,
             indexing_strategy=dict(vector_enabled=True,keyword_enabled=keywords,graph_enabled=graph,wiki_enabled=wiki))
    if graph or wiki or questions or tags:
        check(local_generation)
    for model_id,kind in ((embedding,"Embedding"),(local_generation,"KnowledgeQA")):
        if not model_id:
            continue
        model=owner("models/"+model_id)
        from urllib.parse import urlsplit
        url=urlsplit(model["parameters"]["base_url"])
        check(url.scheme=="http" and url.hostname in ("127.0.0.1","127.0.0.2") and
              model["type"]==kind and model["id"]==model_id)
    if local_generation:
        cfg.update(summary_model_id=local_generation,
                   auto_tag_config=dict(enabled=bool(tags),max_tags=3,model_id=local_generation),
                   question_generation_config=dict(enabled=questions,question_count=2))
        if graph:
            cfg["extract_config"]=dict(enabled=True,tags=["业务场景","条款","岗位类别","行动","例外","条件","结果"],
                text="现场培训交接要求交接双方签收。",
                nodes=[dict(name="现场培训交接"),dict(name="双方签收")],
                relations=[dict(node1="现场培训交接",node2="双方签收",type="要求")],
                custom_instructions="只提取有原文依据的条件、例外、限制和方法。不推断员工身份。不把实践写成规定。")
    kb=owner("knowledge-bases",cfg)["id"]
    for i,label in enumerate(dict.fromkeys(tags)):
        owner("knowledge-bases/"+kb+"/tags",dict(name=label,sort_order=i))
    return kb,dict(vector=True,keywords=keywords,semantic_graph=graph,wiki=wiki,
                   auto_tag=bool(tags),questions=questions,summary=bool(local_generation))
