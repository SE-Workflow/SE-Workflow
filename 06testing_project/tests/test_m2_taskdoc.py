"""M6 契约测试：M2 任务文档参考实现。"""
import pytest

from engine import generate
import taskdoc


@pytest.fixture(scope="module")
def plan():
    return generate("课程管理系统：学生选课、成绩录入、教师发布作业", force_mock=True)


def test_one_doc_per_node_with_matching_ids(plan):
    result = taskdoc.build_task_docs(plan)
    assert len(result["docs"]) == len(plan["nodes"])
    assert {d["task_id"] for d in result["docs"]} == {n["id"] for n in plan["nodes"]}


def test_required_fields_present(plan):
    for doc in taskdoc.build_task_docs(plan)["docs"]:
        assert doc["title"]
        assert doc["owner"]
        assert isinstance(doc["acceptance"], list) and doc["acceptance"]
        assert doc["effort_days"] >= 0


def test_dependencies_reference_existing_tasks(plan):
    ids = {n["id"] for n in plan["nodes"]}
    for doc in taskdoc.build_task_docs(plan)["docs"]:
        assert set(doc["depends_on"]) <= ids
        assert doc["task_id"] not in doc["depends_on"]


def test_requirement_coverage_complete_when_spec_given(plan):
    spec = {"requirements": [{"requirement_id": f"FR-00{i}"} for i in range(1, 4)]}
    result = taskdoc.build_task_docs(plan, spec)
    assert result["coverage"]["ratio"] == 1.0
    assert result["coverage"]["missing"] == []
    assert set(result["coverage"]["covered"]) == {"FR-001", "FR-002", "FR-003"}
    citing = [d for d in result["docs"] if d["requirement_refs"]]
    assert citing and all(d["module"] == taskdoc.REQUIREMENT_MODULE for d in citing)


def test_markdown_lists_every_task_and_requirement(plan):
    spec = {"requirements": [{"requirement_id": "FR-001"}]}
    result = taskdoc.build_task_docs(plan, spec)
    text = taskdoc.render_markdown(result)
    for doc in result["docs"]:
        assert doc["task_id"] in text
    assert "FR-001" in text
