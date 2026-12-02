# 野生动物追踪与研究系统

生态学家、野外考察队员和数据分析师共同追踪野生动物活动轨迹，记录行为观测数据，分析种群迁徙规律后按研究周期汇总报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 物种登记 | `species_register` | 物种档案 | 物种名称、保护等级、分布区域 |
| 追踪设备 | `tracking_device` | 设备档案 | 设备编号、设备类型、佩戴对象 |
| 位置记录 | `location_record` | 位置数据 | 设备编号、经纬度、海拔高度 |
| 行为观测 | `behavior_observe` | 观测记录 | 观测对象、行为类型、起止时间 |
| 栖息地调查 | `habitat_survey` | 调查数据 | 调查区域、植被类型、水源距离 |
| 种群普查 | `population_census` | 普查记录 | 普查区域、目标物种、调查方法 |
| 迁徙路线 | `migration_track` | 迁徙路径 | 追踪个体、起点区域、途经区域 |
| 救护记录 | `rescue_record` | 救护档案 | 救护对象、发现地点、伤病情況 |
| 遗传样本 | `genetic_sample` | 样本档案 | 样本编号、来源个体、样本类型 |
| 巡护记录 | `patrol_record` | 巡护日志 | 巡护路线、巡护人员、发现情况 |
| 影像档案 | `photo_archive` | 影像记录 | 拍摄对象、拍摄地点、影像类型 |
| 研究成果 | `research_output` | 研究产出 | 成果标题、研究主题、作者团队 |
| 威胁评估 | `threat_assessment` | 评估报告 | 评估对象、威胁类别、威胁程度 |
| 装备管理 | `equipment_mgmt` | 装备档案 | 装备名称、装备类型、购入日期 |
| 公众宣教 | `public_education` | 宣教资料 | 资料名称、宣教主题、目标受众 |
| 合作项目 | `cooperation_project` | 项目档案 | 项目名称、合作机构、项目周期 |
| 数据分析 | `data_analysis` | 分析记录 | 分析主题、数据来源、分析方法 |
| 年度总结 | `annual_summary` | 总结报告 | 报告年份、覆盖物种、主要发现 |

### 断报接力台（`/gap-relay`）

追踪设备两班接续处理断报的专用工作台，后端领域服务 `app/services/gap_relay.py`、
路由 `app/routers/gap_relay.py`，数据存于 `gap_relay` 模块文档（聚合根：断报单 +
接班任务 + 现场复核单 + 定位处理回执 + 退回记录 + 实地复核 + 结清依据 + 事件时间线），
并与 `location_record`、`tracking_device` 在同一事务内联动。

种子场景：`GPS-CLA-001`（藏羚羊#A034）2026-04-01 13:00–17:00 中段断报
（单号 `DB-JL-20260401-01`）已由甲班张凤龙移交乙班索南，乙班已到现场但尚未取点；
甲班迟到定位 `location_record#9`（15:20，落在区间内）已收到待确认；
另有来源说不清的独立实测 `location_record#10` 可在结清前退回。

核心规则与接口（动作接口同时兼容通用约定 `POST /api/gap_relay/{id}/actions`、
`POST /api/location_record/{id}/actions`，动作为中文）：

| 动作 | 专用接口 | 规则 |
| --- | --- | --- |
| 看板 / 详情 | `GET /api/gap-relay/board`、`GET /api/gap-relay/gaps/{id}` | 详情含上一班核查视图 `handover_review` |
| 领取现场复核单 | `POST /api/gap-relay/gaps/{id}/claim` | 接班员核对待补时段后领取 |
| 迟到定位送交复核 | `POST /api/gap-relay/location/{locId}/hand-review` | 位置记录页「送交复核」同一动作 |
| 复核确认出处 | `POST /api/gap-relay/location/{locId}/confirm` | 核实采集时段（服务端按区间核算）、实际班次、送入权限；通过才生成 `HZ-` 回执并回写追踪设备 `定位处理回执` |
| 退回来源不清实测 | `POST /api/gap-relay/location/{locId}/return-measurement` | 仅结清前可退；原位置记录与 `TH-` 退回记录都保留，不进结清依据 |
| 提交独立实地复核 | `POST /api/gap-relay/gaps/{id}/submit-field-review` | 凭现场复核单一次提交，新增 `现场实地复核` 位置记录 |
| 核实实地实测 | `POST /api/gap-relay/gaps/{id}/verify-field-review` | 复核员确认乙班实测出处 |
| 结清 | `POST /api/gap-relay/gaps/{id}/settle` | 至少一份已确认依据；补传与实测都核实也只 `closed_gap_count=1` |
| 结束接班任务 | `POST /api/gap-relay/gaps/{id}/end-task` | 如实记录 `field_review_performed`；实测未做时完成标记为否 |
| 回执引用 | `GET /api/gap-relay/receipts/{no}`、`GET /api/gap-relay/devices/{code}/receipts` | 供追踪设备侧引用 |

前端入口：侧边栏「断报接力台」、追踪设备页顶部接力横幅、位置记录页新增「断报接力」
列与行内动作；详情页路由 `/gap-relay/:gapId` 即上一班可复查的断报详情页。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
