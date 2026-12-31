# 开源传播执行计划

目标不是刷 Star，而是让有同类需求的人能复现、评价和贡献。每次只在一个社区发布一次，先收集真实反馈，再决定下一步。

## 已准备好的材料

- 项目主页：https://github.com/wcb1226/xingzhou
- 技术案例：[CASE-STUDY.md](CASE-STUDY.md)
- 使用说明书：[USER-GUIDE.md](USER-GUIDE.md)
- 虚构演示：[DEMO.md](DEMO.md)
- 英文 Quickstart：README 中的英文段落
- 预发布版本：`v0.1.0-alpha`

## 推荐发布顺序

### 第一步：先在项目内发布案例

在 GitHub 发布 `CASE-STUDY.md`，让别人先看到问题、方案和验证，而不是只看到功能列表。

### 第二步：选择一个中文社区

可选方向：掘金、InfoQ、开源中国或相关技术群。只发一篇，不重复刷屏。

标题建议：

> 从“个人云盘”到“可授权共享下载”：一个最小权限设计案例

正文使用 `PRESS-KIT.md` 的中文摘要，并链接技术案例。结尾不要要求 Star，改为征求以下反馈：

- 新成员继承和退组立即失效是否符合你的预期？
- 指定版本交付与共享当前版本是否应该分开？
- 你是否需要这种不接 AI 的轻量共享云盘？

### 第三步：选择一个英文社区

可选方向：Reddit 的 selfhosted/self-hosting 或相关开源讨论区。

标题建议：

> A focused shared-drive permission model: user/group download grants without AI

正文使用下面的英文草稿：

> I built a small shared-drive feature for a real permission problem: upload a file, choose who can download it, and keep everyone else out. It supports individual and group grants, live group membership changes, revocation, and version-specific delivery. Direct group grants follow current membership; message deliveries retain their original snapshot. Each download chunk is authorized on the server, and no AI or public link is required. I wrote up the design and 11 permission tests here: https://github.com/wcb1226/xingzhou/blob/main/docs/CASE-STUDY.md. Feedback on the permission model is welcome.

### 第四步：根据反馈处理

- 有人问使用问题：优先补充 README/FAQ；
- 有人质疑权限语义：用真实代码和测试回答，不夸大结论；
- 有人愿意试用：提供虚构演示，不提供真实数据或公司账号；
- 有重复问题：合并到 FAQ，不重复发新帖。

## 不做什么

- 不买星、不刷账号、不要求互赞；
- 不在无关社区重复发同一个链接；
- 不冒充用户注册社群账号或发广告；
- 不公开公司内网、员工信息、真实业务数据或生产凭据；
- 不把社区反馈写成生产验收或员工认可。

## 衡量指标

每周在 GitHub `Insights → Traffic` 查看：

- 独立访客与来源；
- Clone 数量；
- Issue 和试用反馈；
- README 是否解决了读者问题。

如果阅读多而反馈少，优先改进演示和文档，而不是增加广告频次。

## 真正发布前的确认

每次发布前仍需确认：目标社区、最终文案和是否需要使用个人账号。未经确认不代发。
