"""Analysis depth policy for core, independent of approval and retry limits."""
import re

from .schemas import ProfileDecision

LEVELS = ("quick", "standard", "rigorous")
RISKS = {
    "身份与权限": r"登录|登陆|认证|鉴权|授权|权限|身份验证|\b(login|authentication|authorization|oauth|sso)\b",
    "支付与财务": r"支付|转账|退款|财务|金融|收款|\b(payments?|billing|finance)\b",
    "隐私与合规": r"隐私|个人信息|敏感数据|医疗|病历|法律|合规|\b(privacy|medical|legal|compliance|gdpr)\b",
    "数据删除或迁移": r"删除|清空数据|不可逆|数据迁移|\b(delete|deletion|migration|irreversible)\b",
    "生产部署": r"生产环境|生产部署|部署到生产|正式上线|\bproduction\b",
    "外部集成": r"外部集成|第三方|外部接口|对接|接入外部|外部\s*API|\b(integration|third.party|external api)\b",
    "安全敏感功能": r"安全敏感|信息安全|网络安全|加密|密钥|密码|口令|\b(security|password|encryption|credentials)\b",
}


def select_profile(state, limits, suggestion=None):
    text = "\n".join([state.raw_idea, *(d.note for d in state.human_decisions if d.action == "clarify")])
    data_ids = {asset.input_id for asset in state.data_assets}
    risks = list(dict.fromkeys([label for label, pattern in RISKS.items() if re.search(pattern, text, re.I)]
                               + [risk for item in state.inputs if item.input_id not in data_ids
                                  for risk in item.risks]))
    reasons = []
    if risks:
        reasons.append("涉及" + "、".join(risks))
    length = len(text) + sum(item.characters for item in state.inputs if item.input_id not in data_ids)
    if any(item.count >= limits.rigorous_min_files for item in state.inputs
           if item.source in {"directory", "zip"}):
        reasons.append("已有项目涉及较多文件")
    if length >= limits.rigorous_min_chars:
        reasons.append("输入内容较长")
    if len([key for key in state.document_ids if key not in data_ids]) >= limits.rigorous_min_documents:
        reasons.append("需要交叉核对多份文档")
    if re.search(r"严格分析|深入分析|严谨分析|严格评审|\brigorous\b", text, re.I):
        reasons.append("已要求严格分析")
    if reasons:
        level = "rigorous"
    elif (state.project_kind == "new" and length <= limits.quick_max_chars
          and not re.search(r"约束[:：]|多模块|跨平台|大型项目", text)):
        level = "quick"
        reasons.append("描述简短，未识别到高风险事项")
    else:
        level = "standard"
        reasons.append("需要核对项目范围、约束和验收条件")

    prior = state.profile_history[-1] if state.profile_history else None
    if prior and LEVELS.index(prior.recommended) > LEVELS.index(level):
        level, reasons = prior.recommended, list(prior.reasons)
    if suggestion and LEVELS.index(suggestion) > LEVELS.index(level):
        level = suggestion
        reasons.append("澄清后建议加强复核")
    selected = limits.profile or level
    if prior and (prior.recommended, prior.selected, prior.risks, prior.reasons) == (level, selected, risks, reasons):
        return
    state.profile = selected
    state.profile_history.append(ProfileDecision(
        selected=selected, recommended=level, requested=limits.profile, suggested=suggestion,
        risks=risks, reasons=reasons, revision=state.revision,
    ))


def discussion_policy(state, limits):
    low, high = limits.target_min_topics, limits.target_max_topics
    if state.profile == "quick":
        return [min(low, 2), min(high, 3)]
    if state.profile == "rigorous":
        return [min(high, max(low, 4)), high]
    return [low, high]
