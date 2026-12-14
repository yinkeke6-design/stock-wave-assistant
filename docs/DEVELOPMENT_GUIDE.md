# 开发入门指南

## 阅读顺序
1. 根目录 README：了解项目结构和现有接口。
2. [项目状态](PROJECT_STATUS.md)：了解模块缺口。
3. [贡献指南](../CONTRIBUTING.md)：了解分支、PR、数据和版权规则。
4. [任务清单](TASK_BOARD.md)：选择小任务。
5. [第二轮整改计划](SECOND_ROUND_REPAIR_PLAN.md)：查看验收要求。

## 环境准备
需要 Git、Python 3。只有修改前端或 Pages Functions 时才需要 Node.js。请先检查仓库当前的 requirements.txt、pyproject.toml、package.json 和 .github/workflows，严格按现有 workflow 安装依赖和运行测试，不要猜版本或升级无关依赖。

## Fork 与分支
1. 在 GitHub 打开 https://github.com/yinkeke6-design/stock-wave-assistant 并点击 Fork。
2. 克隆自己的 Fork。
3. 添加原仓库为 upstream，获取最新研究分支。
4. 从 research/vcp-stage2-mainwave-v1 创建独立任务分支，例如 fix/pit-restatement-guard。
5. 只修改认领任务相关文件。

命令示例（替换 YOUR_GITHUB_NAME）：

    git clone https://github.com/YOUR_GITHUB_NAME/stock-wave-assistant.git
    cd stock-wave-assistant
    git remote add upstream https://github.com/yinkeke6-design/stock-wave-assistant.git
    git fetch upstream
    git switch -c fix/your-task upstream/research/vcp-stage2-mainwave-v1

## 先复现，再修改
先查看仓库已有 workflow 中的依赖安装和测试命令，不要假设某个测试脚本一定存在。每项任务都要：
- 先写失败测试，或说明现有测试为何漏掉问题。
- 使用可追溯真实数据，合成数据必须明确标注。
- 核验公开时间、可得时间、修订时间和数据版本。
- 记录命令、输入数据版本/哈希、输出和运行环境。
- 明确 PASS、FAIL、PARTIAL，不得吞异常或静默补零。
- 本阶段不要启动大规模策略回测。

## 提交 PR
提交前运行 git status、git diff --check、git diff；只暂存任务相关文件。推送自己的任务分支后创建 PR：
- Base：research/vcp-stage2-mainwave-v1
- Head：自己的任务分支
- 描述问题、方案、改动文件、测试命令及真实输出、数据来源和限制。
维护者审核合并前，不要声称任务已进入主项目；合并也不代表已部署生产。

## 禁止事项
不得直接改 main 或生产配置；不得启动 EXP-VCP-001 或大规模搜索；不得删除历史成果/Artifacts；不得把 PARTIAL 或 PIT_UNVERIFIED 数据用于严格策略收益结论；不得提交密钥、付费数据或未经授权数据。
