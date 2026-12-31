# Xingzhou · 人力智能体与知识库

![星舟：个人 AI 办公、组织知识与文件协作](docs/social-preview.svg)

> 第一次接触星舟？请先阅读[使用说明书](docs/USER-GUIDE.md)和 [3 分钟完整业务链演示](docs/PRODUCT-DEMO.md)。共享云盘专项见[技术案例](docs/CASE-STUDY.md)。

星舟是一套面向 HR 团队的“个人 AI 办公助手＋组织经验与知识协同平台”。它以统一的 AI 办公入口帮助员工处理文档、保持项目连续性，再把经本人同意分享的经验、正式制度、文件交付和部门公共资料连接起来。

共享云盘是其中的文件协作模块，支持上传后按人员或分组授权下载。它是 RC.15 本轮新增的重要能力，但不代表星舟的全部功能。

## 功能范围

- 统一 AI 办公入口、文档处理、敏感信息提示和额度管理；
- 个人工作空间、项目隔离、短期与长期记忆；
- 经验私稿、本人授权分享、组织知识检索与原文回查；
- 指定版本的文件交付、收件确认、办结状态、工作记录与周期报告；
- 部门共享文件库、人员/分组下载授权、撤销与退组失效；
- 后续通过 DSH 插件连接人力信息平台，先查询汇总，再评估流程自动化。**这是规划方向，不是当前已接通的功能。**

共享云盘模块本身不接入 AI、MCP 或模型检索，不做多人共同编辑。

## 演示与验证入口

- **先理解整体产品**：阅读[完整业务链演示](docs/PRODUCT-DEMO.md)，看个人办公、项目记忆、经验私稿、制度检索、文件交付与共享云盘如何衔接。它是虚构产品演示，不是员工案例或生产验收记录。
- **独立验证共享云盘模块**：运行下方测试命令，可复现该模块的 11 项权限测试和客户端语法检查，不能据此推断整个产品已通过真实模型或生产验收。
- **验证完整部署**：按[使用说明书](docs/USER-GUIDE.md)准备数据组件、HTTPS、模型网关和备份恢复，再分别验收真实模型、实机安装、桌面沙盒、WPS 和业务并发。当前公开快照不是一键安装包。

## Quickstart (English)

Xingzhou is an open-source HR workspace that combines a personal AI office assistant with organizational knowledge and file collaboration. It helps employees handle documents, continue projects with layered memory, reuse consented experience, retrieve trusted policies with sources, and deliver specific file versions with clear status.

Its shared-drive module adds individual and group download grants, live membership changes, and revocation. The module itself does not send uploaded files to AI. Connecting HR platforms through DSH plugins is a future direction, not a capability already included in this snapshot.

For an end-to-end fictional workflow, read [the product walkthrough](docs/PRODUCT-DEMO.md). For the shared-drive module, see [its demo](docs/DEMO.md) and [technical case study](docs/CASE-STUDY.md). For the roadmap, see [ROADMAP.md](docs/ROADMAP.md) and [CHANGELOG.md](CHANGELOG.md). For the ethical outreach plan, see [OUTREACH-PLAN.md](docs/OUTREACH-PLAN.md).

Requirements: Python 3.12 with the dependencies in `services/requirements.txt`, and Node.js for the client syntax check.

```powershell
python -I -B -X utf8 -m unittest discover -s tests -t . -v
node --check extensions/crew/client.js
```

## 当前版本

- RC.15 基线源码：`7d5c0e4`；
- 共享云盘最终实现：`5ae0cad`；
- 本目录为脱敏公开快照，不包含内部 Git 历史、公司配置、真实业务数据或生产凭据。
- 公开仓库与内部 GitLab 分开维护，不做镜像同步，不共用内部资料、账号或提交历史。

**本仓库仍属于隔离验证候选，不是经公司或生产环境验收的正式发行版。**

## 目录说明

| 目录 | 内容 |
|---|---|
| `desktop/` | 登录与桌面接入代码 |
| `extensions/` | 协作、办公和 Prime 插件 |
| `services/` | 组织服务、权限、云盘和业务逻辑 |
| `ops/` | 构建、部署和运维脚本 |
| `platform/` | 模型网关和外发控制 |
| `distribution/` | 发行入口、锁定依赖与技能 |
| `tests/` | 共享云盘权限与界面测试 |
| `docs/` | 公开使用和参考文档 |

## 文件协作模块：共享云盘权限规则

- 上传后默认仅上传者可下载；
- 可授权指定人员或分组；
- 新加入授权分组的成员可下载既有文件，退组后立即失效；
- 上传者退出分组不会误撤销授权，组织账号停用仍会失效；
- 撤销授权立即影响后续列表和下载请求；
- 消息中的指定版本交付仍按原快照处理，不改变其权限语义；
- 已下载到本地的副本无法远程收回。

## 验证

需要 Python 3.12 及 `services/requirements.txt` 中的依赖。使用隔离虚拟环境安装依赖后运行：

```powershell
python -I -B -X utf8 -m unittest discover -s tests -t . -v
node --check extensions/crew/client.js
```

当前共享云盘测试共 11 项，覆盖个人授权、分组成员变化、撤权、上传者退组、账号停用、旧授权兼容和消息快照。

## 部署边界

完整部署还需要独立准备 PostgreSQL、WeKnora、Redis、Neo4j/APOC、Graphiti、文档解析、嵌入服务、HTTPS 和备份恢复环境。本仓库不包含公司数据组件镜像、模型密钥或生产配置。

请先使用虚构账号和数据验证，不要直接导入真实 HR 材料，不要关闭沙盒、权限复验或 HTTPS。

## 许可证与反馈

- 许可证见 `LICENSE`；
- 第三方组件说明见 `NOTICE`；
- 安全问题请按 `SECURITY.md` 处理；
- 贡献方式见 `CONTRIBUTING.md`。
