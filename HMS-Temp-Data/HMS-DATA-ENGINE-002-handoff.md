# HMS-DATA-ENGINE-002 handoff

- 第一轮 A/B/C 已完成，当前分支提交将包含 Schema 9 预演与全书映射审计修复。
- B 使用 `schema.sql`、`schema_extension.sql`、`seed_contract.sql`、`staging_schema.sql`，验证临时库 62 表、`user_version=9`、完整性与外键，并拒绝覆盖已有目标，失败清理 `.partial` 产物。
- C 保留 raw_record 为原始数据保留，legacy 证据/投影为来源证据，映射仅引用实际 Schema 9 表名并输出 asset_id 可追溯分类与外部决策项。
- 定向测试 `tests.test_preview_canon_assets_schema002` 通过，真实 42,606 条审计运行完成。D→E→F→G 留待第二轮。
- D 已修复 Pilot 导入为候选库写入、完整性/外键验证、既有库自动安全备份后原子替换，失败不会删除旧库；C4 聚合落盘于 `HMS-Temp-Data/canon_mapping_audit_42606.json`。
- D 定向验证 `py_compile` 与 Schema 9 预演测试通过。Pilot 全链路未运行，默认 Staging 交付包路径在当前工作区缺失，未触碰正式库；额度窗口接近结束。

- D ��ֵ���Ȳ����ύ 42c1fa0��ǰ�� losslessJson �����߾���ʮ����/��С����ԭʼ���������ܾ��ظ�������˵����ϸ����ܾ��ظ��ֶΡ���������ֵ������Ͳ������𾫶ȡ�
- D Pilot ȫ��·��֤��ɣ�Staging/batches/pilot-001-100 ��������λ�ɹ�������Ŀ¼ Runtime/DevData/Codex/d-pilot-validation-20270101 ���� 227 entities/100 sources��integrity_check=ok��foreign_key_violations=0��ԭ��д����ɣ����� profession_conflicts=2�������й��߱�����ͻ��

- E ������ʷ״̬�ؽ��ύ�����������¼� before/after �����ط�ְҵ�����ܡ�װ��������ʹ�õ�ǰʵ�����½�10/11/12 ְҵ״̬�ع�ͨ����

- F/G ǰ�˱����ύ��������·�߳�ͻ���ڷ����ͼδ�仯ʱ��ȫ���ԣ���ʵ��ͻ�������ر༭����ʾ�������༭��ȡ��������ͱ༭���� revision������ source_type/canon_status��ʹ�û��߰汾�ܾ����ǡ�

- ǰ�� npm install ��ɣ�npm run build �ɹ���tsc + Vite�����������ﰴ�ֿ���в��Իָ�Ϊ���� dist��δ�� node_modules ���� hash ���������ύ��
