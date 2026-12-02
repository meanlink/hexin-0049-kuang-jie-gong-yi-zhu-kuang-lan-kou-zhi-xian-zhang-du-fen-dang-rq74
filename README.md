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

## 换线单：环上三节留底与逐次返修

换线的紧劲会带到环上相邻两节，因此换线单（`thread_orders`，迁移 `050_thread_change_orders.sql`）把待修节与环上两邻节固定为一组三节，全程使用检查单锁定的原模型（`inspected_models`）判档。接口挂在 `/thread-orders`（兼容前缀 `/thread-change-orders`、`/thread-vouchers`），并在 `/inspections/{id}/thread-order` 提供同流程别名；所有接口需携带登录令牌，三个演示账号均可调用（业务规则不按角色分支，便于两名助教并发提交演练）。

1. **建单与留底**：`POST /thread-orders`，体含 `inspection_id` 与 `allowance_cm`（领单线料额度，兼容 `quota_cm`/`budget_cm` 等字段；缺省沿用旧凭证长度 `25+10×目标档`）。系统自动用原模型给已有读数的三节留底；缺读数的邻节在响应 `missing_knots` 中列出，可用 `POST /thread-orders/{id}/baseline`（或建单时带 `readings`/`baseline_readings`）补测，留底落库后不可改写。
2. **领单**：`POST /thread-orders/{id}/claim`；三节留底齐才能领单，领单后 `remaining_cm = allowance_cm - used_cm` 为余量。留底已齐时首次提交返修也会自动领单。
3. **每次返修**：`POST /thread-orders/{id}/attempts`（兼容 `/repairs`），体含 `consumed_cm`（实耗，兼容 `used_cm`/`actual_cm`）与恰好三节的 `readings`（节号必须等于待修节与两环邻节；读数字段兼容 `samples`/`measures` 及 `tension`/`lift` 别名，也接受按节号或角色的映射）。实耗大于余量直接 409 拒收，不建行、不扣线；收下后同事务先扣线（`used_cm`）再用原模型判档。
4. **并发与重试**：订单行 `FOR UPDATE` 串行化同单提交；可选 `attempt_no` 或 `idempotency_key`（`attempt_ref`）做同次返修幂等，无键时按三节读数+实耗的内容指纹去重，两人同时提交同次返修只收一份。判档失败的尝试置 `grade_failed` 且读数、扣线保留，`POST /thread-orders/{id}/attempts/{n}/regrade`（兼容 `/judge`、`/retry`）沿用已收读数重判，不重复扣线；上一次判档未落定前提交新返修返回 409（判完才接下次）。
5. **结单条件**：待修节复测档级低于留底（降档）且两邻节档级均不高于留底（都没升档）才 `passed`，订单置 `closed`、同步消记检查单并在响应 `remaining_cm`/`refund_cm` 给出退余线；否则 `not_passed`，订单保持 `active`，可用余线继续下一次返修。
6. **查询台账**：`GET /thread-orders/{id}`（及 `GET /thread-orders?inspection_id=`）返回留底三节、各次返修的 `attempt_no`、`consumed_cm`/`used_cm`、三节分档与概率、`decision` 比较明细、`verdict` 和累计用线/余量；`GET /inspections/{id}` 也内嵌 `thread_order` 摘要。

上述规则已用真实 PostgreSQL + FastAPI + worker 端到端验证：完整生命周期 55 项断言、6/8 线程同次并发只收一份、判档失败重试不重复扣线、兼容字段与别名前缀均通过。

