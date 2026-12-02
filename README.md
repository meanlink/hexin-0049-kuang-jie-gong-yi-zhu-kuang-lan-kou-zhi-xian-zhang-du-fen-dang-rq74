# 筐阶 · 工艺竹筐篮口织线张度分档

青草坞工艺教室每班交两种小篮口。助教以前复看织线时只记“篮口偏紧”，第二位助教容易量错节位，换线材料也可能按拿错的样筐开出。筐阶登记固定节号、张力和抬升，保留分档概率，在同一节复检后签发匹配的换线单。尺寸和档级用于模拟课堂，样本由固定种子生成。

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:18478/health
docker compose exec -T backend python -m scripts.seed_demo
```

网关、API、数据库端口为 18478、19478、17978，接口清单为 `/openapi.json`。Nginx、FastAPI、Python worker、PostgreSQL、Redis 共五项服务，端口、数据库密码、JWT 与演示开关在 `.env`。

| 账号 | 演示密码 | 工作 |
|---|---|---|
| operator | `operator-hexin-demo` | 建检查单、记录节位、复检并消记换线单 |
| admin | `admin-hexin-demo` | 给两次观测保持高档的工件签发相同材质换线 |
| viewer | `viewer-hexin-demo` | 查看篮口、档级估计和领单 |

## 工作剧本

1. 09:00，开 `ROPE-COURSE-49` 并锁定 12 节竹线篮口 `RIM-BAM-12`。
2. 09:10，测 1、6、12 节。少任意参考节不能分档，超出 12 的节号也拒绝。
3. 09:15，后台拟合 180 条模拟观测。第 6 节张力 56、抬升 10.5 mm，分为第三档。
4. 09:20，助教把复量错填 7 节，系统拒绝。回到第 6 节，重新量得张力 54、抬升 9.5 mm，第三档保持。
5. 09:35，管理员发现藤线批编码与篮口材质冲突，改为竹线 `BAMBOO-SAMPLE-49`，领取 55 cm。
6. 10:00，换线消记须回到第 6 节，工单和材料回执一起关闭。

档级模型按环上相对位置、张力、抬升和纤维标识拟合累积逻辑概率，两个阈值通过正间隔约束，输出三档概率及样本指纹。复检使用工单锁定的同一模型参数。跨两档复检进入重新检查，两个结果均在第 2 档以上时可开领单。`/rims` 管理档案读取，`/inspections` 汇集观察、分档、复检、签发、消记。四套 SQL 迁移定义以上实体与状态，本地开发安装 `backend/requirements.txt` 后以 `uvicorn main:app` 和 `python -m core.queue_worker` 启动。许可证见 `LICENSE`。
