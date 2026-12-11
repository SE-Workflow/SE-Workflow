"""Offline HTTP contract and transaction tests. All records live in temporary databases."""
import copy
import hashlib
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import Settings
from app.database import snapshots
from source_gateway.contract import RequirementsSpec
from source_gateway.main import create_app as gateway
from idea2req.approval import spec_digest
from idea2req.schemas import HumanDecision, OpenIssue

SOURCE = "/api/integrations/requirements"
PLANS = "/api/task-plans"


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cfg = Settings()
        cfg.storage, cfg.database_url = root, "sqlite:///" + str(root / "test.db")
        cfg.source_url, cfg.production, cfg.origins = "", False, set()
        cfg.model_url, cfg.model, cfg.model_key = "https://test.invalid/v1", "test", "test"
        self.folder = root / "exports/case"
        self.folder.mkdir(parents=True)
        sample = Path(__file__).resolve().parents[2] / "01idea2req_project/examples/demo/RequirementsSpec.json"
        frozen = RequirementsSpec.model_validate_json(sample.read_text(encoding="utf-8"))
        frozen.run_id, frozen.run_mode, frozen.approval_id = "case", "model", "HD-001"
        frozen.status = "frozen"
        frozen.status = "frozen"
        frozen.human_decisions = []
        frozen.requirements = [next(item for item in frozen.requirements if item.details.kind == kind)
                               for kind in ("FR", "NFR")]
        ids = {item.requirement_id for item in frozen.requirements}
        frozen.traceability.rows = [row for row in frozen.traceability.rows if row.requirement_id in ids]
        frozen.traceability.reverse = {key: [item for item in values if item in ids]
                                       for key, values in frozen.traceability.reverse.items()}
        frozen.open_issues.append(OpenIssue(issue_id="OI-999", agenda_id="AG-001", summary="来源待确认交付时间",
            source_ids=[], decision_owner="项目负责人", status="deferred"))
        frozen.validation_digest = spec_digest(frozen)
        frozen.human_decisions = [HumanDecision(decision_id=frozen.approval_id, action="approve", actor="验收人",
            note="已查阅", target=f"SRS-{frozen.version:03}", spec_digest=frozen.validation_digest)]
        self.run = dict(run_id="case", stage="COMPLETED", mode="model", specs=[
            dict(version=frozen.version, status="frozen", approval_id=frozen.approval_id,
                 approval_digest=frozen.validation_digest)])
        self.spec = frozen.model_dump(mode="json")
        self.export()
        self.a = self.enterContext(TestClient(gateway(self.folder.parent,"source-token")))
        self.offline = self.bad_model = False
        self.calls = 0
        def read(req):
            self.assertEqual(req.method,"GET")
            if self.offline:
                return httpx.Response(503)
            r=self.a.get(req.url.path,headers={"Authorization":req.headers.get("authorization","")})
            return httpx.Response(r.status_code,content=r.content,headers=r.headers)
        self.b=self.enterContext(TestClient(create_app(cfg,httpx.MockTransport(read),httpx.MockTransport(self.model))))
        r=self.b.post(SOURCE+"/connect",json={"base_url":"http://source.test","token":"source-token"})
        self.assertEqual(r.status_code,201)
        self.assertNotIn("source-token",r.text)
        self.params={"connection_id":r.json()["id"],"project_id":"case"}

    def export(self):
        (self.folder/"Run.json").write_text(json.dumps(self.run))
        (self.folder/f"RequirementsSpec-v{self.spec['version']:03}.json").write_text(
            json.dumps(self.spec, ensure_ascii=False), encoding="utf-8")

    def model(self,req):
        self.calls+=1
        self.assertEqual(req.url.path,"/v1/chat/completions")
        if self.bad_model:
            return httpx.Response(429)
        messages = json.loads(req.content)["messages"]
        data = json.loads(messages[1]["content"])
        if "assigned_tasks" in data:
            self.assertEqual([task["id"] for task in data["decomposed_tasks"]],
                             [task["task_id"] for task in data["assigned_tasks"]])
            output=dict(tasks=[dict(**t,description="检查描述",objective="满足规格",steps=["读取","核验"],inputs=["源文件"],
                outputs=["结果"],deliverables=["报告"],owner_role="开发",priority="P1",estimated_effort=2,
                completion_criteria=["记录完成"],acceptance_criteria=["结果可复查"],risks=[],status="todo") for t in data["assigned_tasks"]])
        elif "decomposition" in data:
            seeds = data["decomposition"]["tasks"]
            self.assertEqual(data["source"]["approval_id"], "HD-001")
            output=dict(summary="隔离测试计划",risks=[],assumptions=[],
                modules=[dict(module_id="M",title="交付",objective="检查",responsibilities=["核验"],deliverables=["报告"])],
                work_packages=[dict(work_package_id="W",module_id="M",title="执行",objective="验收",scope=["检查"],deliverables=["结果"])],
                tasks=[dict(task_id=seed["id"],module_id="M",work_package_id="W",title="改写的标题",
                    requirement_ids=[r["id"]],acceptance_ids=[r["acceptance"][0]["id"]],
                    dependencies=[seeds[i-1]["id"]] if i else [])
                       for i,(seed,r) in enumerate(zip(seeds, data["source"]["requirements"], strict=True))])
        else:
            self.assertEqual(data["status"], "approved")
            self.assertEqual(data["approval_id"], "HD-001")
            self.assertEqual([r["kind"] for r in data["requirements"]], ["FR", "NFR"])
            self.assertIn("测试设计、自动化、质量收口", messages[0]["content"])
            output = dict(summary="隔离测试分解", domain="工作流", scale="小型", platforms=["Web"], tasks=[
                dict(id=f"T{i:02d}", name="核验" + r["id"], description="验证需求并提交报告", module="交付",
                     priority="P0", effort=0.5, agent="qa", acceptance="通过源规格检查")
                for i, r in enumerate(data["requirements"], start=1)
            ])
        return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(output)}}]})

    def sync(self):
        return self.b.post(SOURCE+"/sync",json=self.params)

    def plan(self):
        source=self.sync()
        self.assertEqual(source.status_code,200,source.text)
        r=self.b.post(PLANS+"/generate",json={"snapshot_id":source.json()["id"],"request_id":"once"})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()

    def test_versions_and_documents(self):
        p=self.plan()
        self.assertTrue(p["validation_result"]["passed"])
        self.assertEqual(p["dependencies"]["critical_path"], ["T01", "T02"])
        self.assertEqual(p["dependencies"]["critical_hours"], 8)
        first, second = p["tasks"]
        self.assertEqual(first["title"], "核验FR-001")
        self.assertEqual(first["owner_role"], "质量保障")
        self.assertEqual(first["priority"], "P0")
        self.assertEqual(first["estimated_effort"], 4)
        self.assertEqual(first["acceptance_criteria"], ["通过源规格检查", "结果可复查"])
        self.assertEqual(second["acceptance_ids"], ["AC-NFR-001-01"])
        self.assertEqual(self.plan()["plan_id"],p["plan_id"])
        self.assertEqual(self.calls, 3)
        self.offline=True
        url=PLANS+"/"+p["plan_id"]
        doc=self.b.get(url+"/documents/preview").text
        self.assertEqual(doc.count("\n## "),11)
        self.assertIn("来源待确认交付时间",doc)
        self.assertEqual(self.b.get(url+"/documents/download").text,doc)
        for t in p["tasks"]:
            self.assertIn("### "+t["task_id"],doc)
            for field in ("steps","deliverables","acceptance_criteria"):
                for value in t[field]:
                    self.assertIn(value,doc)
        action=dict(revision=1,actor="测试",note="已复核")
        self.assertEqual(self.b.post(url+"/publish",json=action).status_code,409)
        self.assertEqual(self.b.post(url+"/review",json=action).json()["status"],"reviewed")
        self.assertEqual(self.b.post(url+"/review",json=action).status_code,409)
        self.assertEqual(self.b.post(url+"/publish",json=action|{"revision":2}).json()["status"],"published")
        self.assertEqual(self.b.get(url+"/documents/preview?revision=1").text,doc)
        self.assertEqual(len(self.b.get(url+"/documents").json()),3)
        self.assertEqual(self.b.post(url+"/documents/generate").status_code,200)
        self.assertEqual(self.b.get(url+"/tasks").json(),p["tasks"])
        self.assertEqual(len(self.b.get(url+"/traceability").json()),2)

    def test_concurrent_invalid_edits(self):
        p=self.plan()
        content={k:copy.deepcopy(p[k]) for k in ("summary","modules","work_packages","tasks","risks","assumptions")}
        content["tasks"][0].update(dependencies=["T02","missing"],steps=[],requirement_ids=["UNKNOWN"])
        url=PLANS+"/"+p["plan_id"]
        def edit(i):
            r=self.b.put(url,json={"revision":1,"reason":str(i),"content":content})
            self.assertEqual(r.status_code,201,r.text)
            return r.json()
        with ThreadPoolExecutor(3) as pool:
            copies=list(pool.map(edit,range(3)))
        self.assertEqual(sorted(c["plan_version"] for c in copies),[2,3,4])
        for c in copies:
            self.assertFalse(c["validation_result"]["passed"])
            self.assertEqual(c["dependencies"]["order"],[])
            self.assertEqual(c["validation_result"]["uncovered_requirements"],["FR-001"])
            self.assertEqual(self.b.post(PLANS+"/"+c["plan_id"]+"/review",json=dict(revision=1,actor="测试",note="检查")).status_code,409)
        self.assertEqual(self.b.get(url).json(),p)

    def test_snapshot_hash_and_gates(self):
        first=self.sync().json()
        self.assertEqual(self.sync().json()["change"],"unchanged")
        self.spec["overview"]["core_value"]="新内容"
        self.export()
        self.assertEqual(self.sync().status_code,409)
        source_path = "/api/integration/projects/case/requirements"
        auth = {"Authorization": "Bearer source-token"}
        self.assertFalse(self.a.get(source_path + "/versions", headers=auth).json()[0]["eligible"])

        revised = RequirementsSpec.model_validate(self.spec)
        revised.version = revised.traceability.spec_version = 2
        revised.approval_id = "HD-002"
        revised.human_decisions = []
        revised.validation_digest = spec_digest(revised)
        revised.human_decisions.append(HumanDecision(decision_id="HD-002", action="approve", actor="验收人",
            note="已审阅第 2 版", target="SRS-002", spec_digest=revised.validation_digest))
        self.spec = revised.model_dump(mode="json")
        self.run["specs"].append(dict(version=2, status="frozen", approval_id=revised.approval_id,
                                      approval_digest=revised.validation_digest))
        self.export()
        second=self.sync().json()
        self.assertEqual(second["change"],"changed")
        self.assertNotEqual(first["hash"],second["hash"])
        self.assertEqual(hashlib.sha256(self.b.get("/api/snapshots/"+first["id"]+"/file").content).hexdigest(),first["hash"])
        self.run["mode"]="mock"
        self.export()
        self.assertEqual(self.sync().status_code,409)
        self.run["mode"]="model"
        self.spec["human_decisions"][0]["target"]="SRS-001"
        self.export()
        self.assertEqual(self.sync().status_code,409)
        self.assertEqual(self.calls,0)

    def test_stale_snapshot_is_checked_before_planning(self):
        synced = self.sync()
        identifier = synced.json()["id"]
        with self.b.app.state.store.engine.begin() as db:
            db.execute(snapshots.update().where(snapshots.c.id == identifier).values(original="{}"))
        result = self.b.post(PLANS + "/generate", json={"snapshot_id": identifier})
        self.assertEqual(result.status_code, 409)
        self.assertEqual(self.calls, 0)

    def test_normalized_preview_without_freeze_evidence_cannot_generate(self):
        identifier = self.sync().json()["id"]
        store = self.b.app.state.store
        source = store.snapshot(identifier)["spec"]
        original = json.dumps(source, ensure_ascii=False)
        digest = hashlib.sha256(original.encode("utf-8")).hexdigest()
        with store.engine.begin() as db:
            db.execute(snapshots.update().where(snapshots.c.id == identifier).values(original=original, hash=digest))
        self.assertEqual(self.b.get(f"/api/snapshots/{identifier}").status_code, 200)
        result = self.b.post(PLANS + "/generate", json={"snapshot_id": identifier})
        self.assertEqual(result.status_code, 409)
        self.assertEqual(self.calls, 0)

    def test_connection_and_failures(self):
        self.assertEqual(self.a.get("/api/integration/projects").status_code,401)
        self.assertEqual(self.a.post("/api/integration/projects").status_code,405)
        self.assertEqual(self.b.post(SOURCE+"/test",json={"connection_id":self.params["connection_id"]}).json()["project_count"],1)
        self.bad_model=True
        self.assertEqual(self.b.post(PLANS+"/generate",json={"snapshot_id":"missing"}).status_code,404)
        self.assertEqual(self.b.post(PLANS+"/generate",json={"snapshot_id":self.sync().json()["id"]}).status_code,502)
        self.assertEqual(self.b.get(PLANS).json(),[])
