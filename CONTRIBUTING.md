# 贡献指南 (Contributing to Dify Learning)

感谢你关注并愿意为 **Dify Learning** 贡献知识沉淀、工作流示例或文档改进！本项目基于 VitePress Zenith 架构模板构建，致力于打造系统化的 Dify 深度学习知识库与工程实践矩阵。

在提交任何 Pull Request (PR) 之前，请花费几分钟阅读本指南。

---

## 🛠️ 本地开发环境准备

- **Node.js**: `>= 20.0.0`
- **包管理器**: `pnpm` (推荐 `>= 9.0.0`)
- **Git**: 具备标准的 Git CLI 环境（Windows 用户推荐使用 Git Bash 或 WSL）

```bash
# 1. 克隆本仓库到本地
git clone https://github.com/atengk/dify-learning.git
cd dify-learning

# 2. 安装项目依赖（使用锁定版本）
pnpm install

# 3. 启动本地开发服务器（支持热重载，默认端口 5173）
pnpm dev
```

---

## 📋 代码与提交规范

### 1. 规范化提交 (Conventional Commits)
本项目集成 `git-cliff` 自动提取更新日志。请确保所有 Commit 消息严格遵循规范格式：

```
<type>(<scope>): <清晰中文简述>
```

- **语义化类型清单**（与 CI 门禁及 PR 模板严格 1:1 对齐）：
  - `feat`: 新增业务功能或组件特性
  - `fix`: 缺陷与漏洞修复
  - `docs`: 文档变动与注释调整
  - `style`: 代码格式化（不影响运行逻辑）
  - `refactor`: 代码重构（非新功能、非修复）
  - `perf`: 性能与运行效率优化
  - `test`: 单元测试或端到端测试用例补充
  - `build`: 构建工具链、打包体系或外部依赖升级变动
  - `ci`: CI/CD 自动化流水线配置与脚本调整
  - `chore`: 常规例行维护与脚手架更新
  - `revert`: 撤销与回滚先前的提交
- **提交守卫钩子**：项目内置了纯原生 `.githooks/commit-msg` 钩子。首次运行提交脚本或手动配置 `git config core.hooksPath .githooks` 即可自动生效，拦截非合规提交并智能放行 Merge / Revert。
- **提交助手**：你可以直接在终端运行交互式向导，或在脚本/AI 中通过参数化命令快速提交：
  ```bash
  # 交互式向导
  pnpm commit

  # 自动化/参数化提交 (推荐先精准 git add，再调用助手)
  bash scripts/commit.sh -t feat -s core -m "实现新功能" -p -y
  ```

### 2. 质量门禁与预检红线
在推送代码或创建 PR 之前，必须在本地运行并通过以下自检命令：

```bash
# 严格类型检查（严禁引入类型断言或缺失类型报错）
pnpm typecheck

# 生产级静态构建（验证产物编译无异常）
pnpm build
```

- **零绝对路径红线**：所有 Markdown 文档与源码间互链 100% 采用相对路径，严禁包含任何宿主机绝对路径。
- **SSR 防御**：任何涉及浏览器专属 API（`window` / `document` / `localStorage`）的交互组件，必须具备 `typeof window !== 'undefined'` 卫语句拦截。

---

## 🚀 维护者发版流程

项目内置全生命周期发版防呆脚本（具备 5 大前置自检、版本号推导与演练模式）：

```bash
# 演练模式：仅执行 5 大自检与规划预览，不修改任何 Git 状态
pnpm release -- --dry-run

# 交互式发版：按提示输入版本号或执行 SemVer 语义化发版
pnpm release v1.2.0
```

发版脚本会自动联动更新 `package.json` 中的版本号、创建附注 Git Tag 并执行原子合并推送（`git push origin $CURRENT_BRANCH $TARGET_VERSION`），自动触发云端 Release 制品归档与五维 Docker 容器镜像构建（内置防双跑拓扑门禁）。

---

## 📦 8 大生产部署流水线模版资产
本项目默认使用 GitHub Actions 自动将静态文档站点部署至 GitHub Pages。若你的团队计划将站点部署至其它外部云平台或自建运维基础设施，我们在 [`.github/workflow-templates/`](./.github/workflow-templates/) 中沉淀了 8 套开箱即用的工业级部署模版：
- **全球边缘 Serverless**：Vercel、Cloudflare Pages、Cloudflare Workers
- **公有云静态托管与 CDN**：AWS S3 & CloudFront
- **容器化与自建基础设施**：云主机 SSH Docker Compose 滚动更新、Kubernetes (kubectl)、通用 Webhook 触发器

详细配置指引与所需 Secret 清单请参阅 [流水线模版库文档 (.github/workflow-templates/README.md)](./.github/workflow-templates/README.md)。

---

## 🤝 社区准则与安全政策

- **行为准则**：参与本项目社区讨论与协同开发，请共同遵守 [行为准则 (CODE_OF_CONDUCT.md)](./CODE_OF_CONDUCT.md)。
- **安全漏洞报告**：发现疑似安全隐患，请勿在公开 Issue 披露，请遵循 [安全策略 (SECURITY.md)](./SECURITY.md) 通过 GitHub Advisories 或私密邮箱联络维护者。

---

## 📄 开源许可证

本项目遵循 [Apache License 2.0](./LICENSE) 开源协议。提交任何 Pull Request 即代表你同意将你的贡献在 Apache-2.0 协议条款下进行开源分发。

