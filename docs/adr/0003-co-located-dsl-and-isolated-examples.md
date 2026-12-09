---
status: accepted
---

# 0003. 文档、脱敏 DSL 与隔离示例工程同构决策

为了实现“项目级实战”可阅读、可导入、可运行的目标，我们决定在仓库根目录增设 `dsl/` 归档可导入的脱敏应用编排定义，并在 `examples/` 下以各自独立的子工程形式维护 Python 与 TypeScript 集成代码，与根目录的 VitePress 文档构建环境彻底隔离。

## 考虑备选

- **纯 Markdown 静态文档仓库**：仅在正文粘贴代码与 YAML 片段，难以独立运行验证，容易随时间腐化失效；
- **在根目录 `package.json` 中混装示例依赖**：会将 FastAPI/Python 工具链或业务 SDK 依赖耦合进 VitePress 静态站点与 Docker 镜像构建流程，拖慢 CI 并引发依赖冲突；
- **根目录 `dsl/` + 独立子工程 `examples/` 同构（采纳）**：文档、DSL 与可运行业务代码保留在同一仓库内同版本演进，同时各自拥有独立的依赖清单与校验生命周期。

## 产生的后果

- `examples/` 下新增实战项目时必须提供独立依赖声明（如 `pyproject.toml` 或子目录 `package.json`）与验证命令；
- CI 与静态构建流程（`pnpm build`、`Dockerfile`）不会受示例项目运行时依赖污染；
- 入库任何 `dsl/*.yml` 与 `examples/` 文件前必须经过真实环境验证与强制脱敏检查。
