"""Lookup of skills by name."""

from collections.abc import Iterable, Iterator

from hic_svnt_nexus.harness.skill import Skill


class SkillRegistry:
    """Holds the skills available to the harness."""

    def __init__(self, skills: Iterable[Skill] = ()) -> None:
        self._skills: dict[str, Skill] = {}
        for skill in skills:
            self.register(skill)

    def register(self, skill: Skill) -> None:
        if skill.name in self._skills:
            raise ValueError(f"skill already registered: {skill.name}")
        self._skills[skill.name] = skill

    def __iter__(self) -> Iterator[Skill]:
        return iter(self._skills.values())

    def get(self, name: str) -> Skill | None:
        return self._skills.get(name)
