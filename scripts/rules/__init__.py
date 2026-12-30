"""House rules that can be checked. Each rule is one file with check(root) -> list of problems, and a test."""

from scripts.rules import agents_md_sync, anatomy_names_every_module, layers, rule_hygiene, short_comments

RULES = [layers, short_comments, anatomy_names_every_module, rule_hygiene, agents_md_sync]
