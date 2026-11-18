"""
ai/prompts/registry.py — Prompt 模板注册中心
对齐 TS 版 registry.ts：
模板注册、版本查询、变量插值 fill_template()
（2026-08-03：fill_template 改用 Jinja2 渲染，支持 {% if %} 条件区块）
"""
from typing import Dict, List, Optional

import jinja2
from ai.tracing import record

from ai.templates.types import PromptTemplate, FilledPrompt
from ai.prompts.v1_generate import v1_generate_question
from ai.prompts.v1_analyze import v1_analyze_answer
from ai.prompts.v1_summarize_memory import v1_summarize_memory
from ai.prompts.v2_generate import v2_generate_question
from ai.prompts.v2_analyze import v2_analyze_answer
from ai.prompts.v2_summarize_memory import v2_summarize_memory
from ai.prompts.v1_summarize_day import v1_summarize_day
from ai.prompts.v2_summarize_day import v2_summarize_day
from ai.prompts.v3_generate import v3_generate_question
from ai.prompts.v3_0_generate import v3_0_generate_question
from ai.prompts.v3_1_generate import v3_1_generate_question
from ai.prompts.v3_analyze import v3_analyze_answer
from ai.prompts.v3_0_analyze import v3_0_analyze_answer
from ai.prompts.grounded_echo import grounded_echo
from ai.prompts.grounded_profile import grounded_profile
from ai.prompts.v1_extract_keywords import v1_extract_keywords
from ai.prompts.v1_echo import v1_echo
from ai.prompts.v1_profile_update import v1_profile_update
from ai.prompts.v2_profile_update import v2_profile_update
from ai.prompts.v1_condense_record import v1_condense_record
from ai.prompts.regenerate_question import regenerate_question


# ---- 注册所有模板 ----
_registry: Dict[str, List[PromptTemplate]] = {}


def register(template: PromptTemplate) -> None:
    """注册一个模板（同版本号去重）"""
    name = template.name
    if name not in _registry:
        _registry[name] = []
    versions = _registry[name]
    if not any(v.version == template.version for v in versions):
        versions.append(template)


# 应用启动时自动注册
register(v1_generate_question)
register(v1_analyze_answer)
register(v1_summarize_memory)
register(v2_generate_question)
register(v2_analyze_answer)
register(v2_summarize_memory)
register(v1_summarize_day)
register(v2_summarize_day)
register(v3_0_generate_question)  # 旧版 v3.0（保留供回滚/对照）
register(v3_1_generate_question)  # 旧版 v3.1（保留供回滚/对照）
register(v3_generate_question)  # 当前主力 v3.2（最后注册 = get_latest）
register(v3_0_analyze_answer)
register(v3_analyze_answer)
register(v1_extract_keywords)
register(v1_echo)
register(grounded_echo)
register(v1_profile_update)  # 旧版 v1.0（保留供回滚/对照）
register(v2_profile_update)  # 旧版原文保留
register(grounded_profile)
register(v1_condense_record)
register(regenerate_question)


# ---- 公开 API ----


def get_latest(name: str) -> Optional[PromptTemplate]:
    """获取指定模板的最新版本"""
    versions = _registry.get(name)
    if not versions:
        return None
    return versions[-1]


def get_version(name: str, version: str) -> Optional[PromptTemplate]:
    """获取指定模板的指定版本"""
    versions = _registry.get(name)
    if not versions:
        return None
    for v in versions:
        if v.version == version:
            return v
    return None


def list_versions(name: str) -> List[PromptTemplate]:
    """列出某模板的所有版本"""
    return _registry.get(name, [])


def list_all_templates() -> List[str]:
    """列出所有已注册的模板名"""
    return list(_registry.keys())


def fill_template(
    name: str,
    variables: Dict[str, str],
    version: Optional[str] = None,
) -> Optional[FilledPrompt]:
    """
    填充模板变量，返回可直接发给 LLM 的 messages。
    使用 Jinja2 渲染：支持 {{变量}} 插值与 {% if %} 条件区块。
    缺失变量渲染为空字符串（容错，不抛异常）。
    """
    template = get_version(name, version) if version else get_latest(name)
    if template is None:
        print(f"[PromptRegistry] 模板 {name}{' v' + version if version else ''} 不存在")
        return None

    # 检查必填变量
    for v in template.variables:
        if variables.get(v) is None:
            print(f"[PromptRegistry] 模板 {name} 缺少变量: {v}")

    # Jinja2 渲染（autoescape=False，未定义变量为空字符串）
    try:
        env = jinja2.Environment(keep_trailing_newline=True)
        system = env.from_string(template.system).render(**variables)
        user = env.from_string(template.user).render(**variables)
    except Exception as e:
        print(f"[PromptRegistry] 模板 {name} 渲染失败: {e}")
        return None

    record("template_rendered", template_name=template.name, template_version=template.version)
    return FilledPrompt(
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        template_version=template.version,
        template_name=template.name,
    )


def register_template(template: PromptTemplate) -> None:
    """动态注册一个模板（用于运行时加载实验性 prompt）"""
    register(template)
