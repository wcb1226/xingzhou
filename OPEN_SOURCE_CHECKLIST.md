# GitHub 发布检查清单

## 已完成

- 筛选公开源码、测试和文档，未带入内部 Git 历史；
- 编写 README、LICENSE、NOTICE、SECURITY、CONTRIBUTING 和 .gitignore；
- 11 项测试和客户端语法检查通过；敏感信息扫描未发现内部主机、个人路径或私钥特征。

## 需要你确认或亲手完成

1. 将 `LICENSE` 中的 `<你的名字>` 替换为真实作者名；如不想使用 MIT，先替换许可证再发布。
2. 逐项复核 `NOTICE` 中的第三方许可证，必要时补许可证原文或替换不可公开分发的组件。
3. 决定 GitHub 仓库名，先创建 **Private** 仓库，不初始化 README。
4. 确认 GitHub SSH 或细粒度 PAT 已配置，私钥/令牌不进入仓库。
5. 在候选目录执行：

```powershell
git init
git config user.name "你的 GitHub 用户名"
git config user.email "你的 GitHub 邮箱"
git add .
git commit -m "Initial public snapshot"
git branch -M main
git remote add origin git@github.com:<你的用户名>/<仓库名>.git
git push -u origin main
```

6. 在私有仓库复核源码、历史、许可证和 README，确认后改为 Public。
7. 开启分支保护和 Secret Scanning，再创建 `v0.1.0-alpha` 或 `v0.1.0-rc.1`。

不要执行 `git push --mirror`，不要上传内部完整历史、数据库、密钥或真实业务数据。
