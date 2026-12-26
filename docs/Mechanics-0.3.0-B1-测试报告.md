# Mechanics 0.3.0 B1 测试报告

## 环境

- Linux 容器
- Python 3.13.5
- FastAPI/Pydantic 使用工程固定依赖兼容环境
- 所有数据库均为测试临时目录
- 未访问 Windows 正式数据库

## 后端测试

执行：

```bash
HMS_DATA_DIR=<temporary absolute path> python -m unittest discover -s tests -v
```

结果：**28 项通过**（2026-12-26 最终复测）。

覆盖：
- 原 Foundation API 工作流；
- 属性定义创建、编辑、归档；
- 属性来源和 A-E 证据等级；
- 默认值策略校验；
- 资源属性约束；
- 属性被职业成长引用后的 key 稳定性；
- 归档不删除职业成长引用；
- Schema 5 → 6 迁移；
- Schema 4 → 6 迁移；
- 旧 JSON 格式 2/3/4 和新格式 5 的兼容；
- 职业成长历史版本和过期编辑保护；
- 备份、恢复、共享数据目录及迁移失败保护。

## 未完成/无法验证

- Windows Python 3.12 尚未实测；
- npm 依赖安装因当前环境网络/缓存不可用而超时；
- Vite 构建及最终 dist 尚未更新；
- 浏览器端到端测试尚未运行；
- 不可将本源码包当作可直接覆盖安装的正式更新包；
- 正式数据库没有打开、迁移或写入。
