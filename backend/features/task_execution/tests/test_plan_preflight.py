from backend.features.task_execution.engine.plan_preflight import plan_issues


def test_inputs_require_a_path_and_schedule_must_respect_it():
    plan = {
        "tasks": [
            dict(task_id="A", task_type="implementation", deliverables=["order-core 源码"]),
            dict(task_id="B", task_inputs=["order-core 接口"], task_outputs=["订单页"]),
            dict(task_id="C", task_inputs=["订单页"], task_type="integration", task_name="最终验收"),
        ],
        "dependencies": [dict(source_task_id="B", target_task_id="C")],
        "schedule": {"order": ["B", "A", "C"]},
    }
    errors = plan_issues(plan)
    assert any("order-core" in error for error in errors)
    assert any("提前验收" in error for error in errors)
    plan["dependencies"].append(dict(source_task_id="A", target_task_id="B"))
    assert plan_issues(plan) == ["排期顺序错误，A 应先于 B"]
    plan["schedule"]["order"] = ["A", "B", "C"]
    assert not plan_issues(plan)


def test_e2e_setup_can_precede_development_but_execution_needs_implementation():
    test = dict(task_id="T", task_type="test", task_name="端到端测试")
    plan = {"tasks": [dict(task_id="D", task_type="implementation", task_phase="核心开发"), test]}
    assert not plan_issues(plan)
    test["acceptance_criteria"] = ["在浏览器完成验收"]
    assert "端到端" in plan_issues(plan)[0]
    plan["dependencies"] = [dict(source_task_id="D", target_task_id="T")]
    assert not plan_issues(plan)
