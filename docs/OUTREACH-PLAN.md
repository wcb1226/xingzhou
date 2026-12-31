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

### 第一步：先介绍整体，再发布专项案例

先用 README 和使用说明书介绍星舟整体定位，再用 `CASE-STUDY.md` 深入讨论共享云盘模块。不要把一个模块的权限设计当成整个产品的介绍。

### 第二步：选择一个中文社区

可选方向：掘金、InfoQ、开源中国或相关技术群。只发一篇，不重复刷屏。

标题建议：

> 星舟：把个人 AI 办公、组织经验与知识协同连成一套系统

正文使用 `PRESS-KIT.md` 的中文摘要，并链接 README 和使用说明书。共享云盘技术案例作为后续专项内容。结尾不要要求 Star，改为征求以下反馈：

- 个人记忆、组织经验与正式制度的分层是否符合你的使用习惯？
- 经验先形成私稿、本人同意后再分享的流程是否合理？
- 指定版本交付与共享云盘当前分组授权的规则是否清楚？

### 第三步：选择一个英文社区

可选方向：Reddit 的 selfhosted/self-hosting 或相关开源讨论区。

标题建议：

> Xingzhou: personal AI office work with organizational knowledge and file collaboration

正文使用下面的英文草稿：

> I built Xingzhou as an HR workspace that connects personal AI office work with organizational knowledge and file collaboration. It supports document work, layered project and personal memory, consented experience sharing, source-based policy retrieval, version-specific delivery, and departmental shared files. Its shared-drive module adds user/group download grants and server-side revocation without sending uploaded files to AI. The repository includes a user guide and 11 tests for that module: https://github.com/wcb1226/xingzhou. This is an isolated validation candidate, and feedback on the overall workflow or module boundaries is welcome.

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
