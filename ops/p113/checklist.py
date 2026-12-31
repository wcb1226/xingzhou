"""Generate site worksheets with no credentials, staff records or sign-off defaults."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from delivery import emit, RELEASE, KIT

def cases():
    for identity in ("甲","乙"):
        for action,expect in [
            ("开通","独立标识和受管设备"),("登录","仅见本人空间和已分配范围"),
            ("改名","本人历史仍在，旧名不能冒用"),("退出","旧票据不能继续请求"),
            ("恢复","旧凭据失效，本人用新凭据进入"),("停用","旧会话不能续期，重新登录失败")]:
            yield "G37",identity+action,expect
    for state,expect in [
        ("同组","可查看获准原件"),("异组","不可见"),("个人获准","仅见指定资料"),
        ("明确拒绝","不可见"),("调组","旧资料不可见，新范围按新授权"),("资格到期","旧资料不可见")]:
        for channel in ("WeKnora 本人会话","星舟侧栏","组织工具","旧链接重新加载"):
            yield "G18",state+" · "+channel,expect
    for change in ("撤回原件","撤回反馈","撤回摘要外发许可","撤销成员资格"):
        for path in ("搜索","原文与引用","图关系及后台摘要"):
            for kind in ("直接","衍生","无关"):
                expected="不受变化影响的获准对照仍可使用"
                if kind!="无关":
                    expected={"撤回原件":"旧依据不再生效，独立事实保留","撤回反馈":"该反馈不再参与判断，原经验仍可参考",
                        "撤回摘要外发许可":"模型不再获得该摘要或依赖摘要的内容，人工权限单独判断",
                        "撤销成员资格":"被撤成员无法重新取得该组依据，其他成员按原范围"}[change]
                yield "G29"," · ".join((change,path,kind)),expected
    for action,expected in [
        ("同名新账号与换机","不继承旧目录、票据、原生凭据或历史"),
        ("已签终端首次安装、升级、回退","两个终端签名通过，版本与服务匹配，个人材料仍隔离"),
        ("代理断流、上游超时、重启","不重发已提交的请求，核对在途款，必要时重新登录"),
        ("后台停止及恢复","告警送达，当班人可查状态。停图仍可查获准原件"),
        ("受管出口允许、拒绝、撤回","主对话、标题、压缩、辅助、私稿逐请求可核账，不存正文"),
        ("独立后台令牌轮换","后台单独续权，不能沿用发布者会话"),
        ("空环境恢复","原件、向量、图、授权和账目核对，撤权无回退，已有回执不重投"),
        ("解冻前核实","实际耗时不超 4 小时，普通资料损失不超 24 小时，最新撤权及账目零丢失")]:
        yield "运行",action,expected

def worksheet():
    return dict(release=RELEASE,kit_sha256=KIT,site_id="",employee_release=False,
      checks=[dict(id=f"S{i:03}",goal=g,action=a,expected=e,observed="",owner_ref="",checked_at="",
                   proof_ref="",result="pending",repeat_if="") for i,(g,a,e) in enumerate(cases(),1)],
      restore={k:dict(snapshot_id="",utc="",proof_ref="",verified=False)
               for k in ("organization_db","weknora_db","originals","vector_indexes","neo4j","graphiti",
                         "release_config","latest_revocations","usage_and_wallet","inflight_receipts")})
if __name__=="__main__":emit(Path(sys.argv[1]),worksheet())
