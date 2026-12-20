from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sbt_bot.db.models import (
    ChatBinding,
    LessonNote,
    Report,
    ScheduleEntry,
    SessionEntry,
    StudyGroup,
    User,
)


@dataclass(frozen=True, slots=True)
class ParsedLessonDTO:
    """Normalized lesson record produced by a schedule parser."""

    group_name: str
    stage: str
    course: int
    week_number: int
    day_of_week: int
    lesson_number: int
    subgroup: int
    time_range: str
    subject: str
    auditorium: str | None = None
    teacher: str | None = None
    lesson_type: str | None = None


class UserRepository:
    """Async data-access methods for Telegram users."""

    async def list_favorites(self, user_id: int) -> list[str]:
        user = await self.get(user_id)
        return user.favorite_groups.split(",") if user and user.favorite_groups else []

    async def toggle_favorite(self, user_id: int, group_name: str) -> tuple[bool, list[str]]:
        user = await self.get(user_id)
        if user is None:
            return False, []
        favorites = await self.list_favorites(user_id)
        added = group_name not in favorites
        if not added:
            favorites.remove(group_name)
        elif len(favorites) >= 3 or not group_name or "," in group_name:
            return False, favorites
        else:
            favorites.append(group_name)
        user.favorite_groups = ",".join(favorites)
        await self.session.commit()
        return added, favorites

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: int) -> User | None:
        return await self.session.get(User, user_id)

    async def set_teacher_mode(self, user_id: int, teacher_name: str | None) -> None:
        user = await self.get(user_id)
        if user:
            user.teacher_name = (teacher_name or "").strip() or None
            user.role = "teacher" if user.teacher_name else "student"
            await self.session.commit()

    async def set_head_group(self, user_id: int, group_name: str | None) -> bool:
        user = await self.get(user_id)
        if not user:
            return False
        user.head_group = group_name
        await self.session.commit()
        return True

    async def list_group_members(self, group_name: str) -> list[User]:
        stmt = select(User).filter_by(selected_group=group_name, role="student", is_banned=False)
        return list(await self.session.scalars(stmt))

    async def upsert(
        self,
        *,
        user_id: int,
        username: str | None,
        first_name: str | None,
        chat_id: int | None,
    ) -> User:
        user = await self.session.get(User, user_id)
        if user is None:
            user = User(
                id=user_id,
                username=username,
                first_name=first_name,
                chat_id=chat_id,
            )
            self.session.add(user)
        else:
            user.username = username
            user.first_name = first_name
            user.chat_id = chat_id
        await self.session.commit()
        return user

    async def set_stage(self, user_id: int, stage: str) -> None:
        user = await self.session.get(User, user_id)
        if user is not None:
            user.selected_stage = stage
            await self.session.commit()

    async def set_course(self, user_id: int, course: int) -> None:
        user = await self.session.get(User, user_id)
        if user is not None:
            user.selected_course = course
            await self.session.commit()

    async def set_group(self, user_id: int, group_name: str) -> None:
        user = await self.session.get(User, user_id)
        if user is not None:
            user.selected_group = group_name
            await self.session.commit()

    async def select_active_group(self, user_id: int, name: str) -> bool:
        user = await self.get(user_id)
        group = await self.session.scalar(select(StudyGroup).filter_by(name=name, is_active=True))
        if not user or not group:
            return False
        user.selected_group = group.name
        user.selected_stage = group.stage
        user.selected_course = group.course
        await self.session.commit()
        return True

    async def set_subgroup(self, user_id: int, subgroup: int) -> None:
        if subgroup not in (0, 1, 2):
            raise ValueError("Invalid subgroup")
        user = await self.get(user_id)
        if user is not None:
            user.selected_subgroup = subgroup
            await self.session.commit()

    async def _require_user(self, user_id: int) -> User:
        user = await self.get(user_id)
        if user is None:
            raise ValueError("Unknown user")
        return user

    async def toggle_notify_changes(self, user_id: int) -> bool:
        user = await self._require_user(user_id)
        user.notify_changes = enabled = not user.notify_changes
        await self.session.commit()
        return enabled

    async def toggle_compact_mode(self, user_id: int) -> bool:
        user = await self._require_user(user_id)
        user.compact_mode = enabled = not user.compact_mode
        await self.session.commit()
        return enabled

    async def cycle_digest_mode(self, user_id: int) -> str:
        user = await self._require_user(user_id)
        modes = ("off", "morning", "evening", "both")
        user.digest_mode = mode = modes[(modes.index(user.digest_mode) + 1) % len(modes)]
        await self.session.commit()
        return mode

    async def list_change_subscribers(self, group_names: Sequence[str]) -> list[User]:
        stmt = select(User).where(
            User.is_banned.is_(False),
            User.notify_changes.is_(True),
            User.selected_group.in_(group_names),
        )
        return list(await self.session.scalars(stmt))

    async def list_digest_subscribers(self, modes: Sequence[str]) -> list[User]:
        stmt = select(User).where(
            User.is_banned.is_(False),
            User.selected_group.is_not(None)
            | ((User.role == "teacher") & User.teacher_name.is_not(None)),
            User.digest_mode.in_(modes),
        )
        return list(await self.session.scalars(stmt))

    async def get_admin_stats(self) -> dict[str, object]:
        groups, entries = await ScheduleRepository(self.session).count_schedule_stats()
        users = select(func.count(), func.count().filter(User.is_banned.is_(True))).select_from(
            User
        )
        total, banned = (await self.session.execute(users)).one()
        popular = (
            select(User.selected_group, func.count())
            .where(User.selected_group.is_not(None), User.selected_group != "")
            .group_by(User.selected_group)
            .order_by(func.count().desc(), User.selected_group)
            .limit(5)
        )
        reports = select(Report).order_by(Report.created_at.desc(), Report.id.desc()).limit(5)
        return {
            "total_users": total,
            "banned_users": banned,
            "active_groups": groups,
            "total_entries": entries,
            "top_groups": [(name, count) for name, count in await self.session.execute(popular)],
            "recent_reports": list(await self.session.scalars(reports)),
        }

    async def is_banned(self, user_id: int) -> bool:
        stmt = select(User.is_banned).where(User.id == user_id)
        result = await self.session.scalar(stmt)
        return bool(result)

    async def set_ban(self, user_id: int, banned: bool) -> bool:
        user = await self.session.get(User, user_id)
        if user is None:
            return False
        user.is_banned = banned
        await self.session.commit()
        return True


class ScheduleRepository:
    """Async data-access methods for study groups and schedule entries."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_stages(self) -> list[str]:
        stmt = (
            select(StudyGroup.stage)
            .where(StudyGroup.is_active.is_(True))
            .distinct()
            .order_by(StudyGroup.stage)
        )
        rows = await self.session.scalars(stmt)
        return list(rows)

    async def list_courses(self, stage: str) -> list[int]:
        stmt = (
            select(StudyGroup.course)
            .where(StudyGroup.stage == stage, StudyGroup.is_active.is_(True))
            .distinct()
            .order_by(StudyGroup.course)
        )
        rows = await self.session.scalars(stmt)
        return list(rows)

    async def list_groups(self, stage: str, course: int) -> list[str]:
        stmt = (
            select(StudyGroup.name)
            .where(
                StudyGroup.stage == stage,
                StudyGroup.course == course,
                StudyGroup.is_active.is_(True),
            )
            .order_by(StudyGroup.name)
        )
        rows = await self.session.scalars(stmt)
        return list(rows)

    async def search_groups(self, query: str, limit: int = 10) -> list[str]:
        stmt = (
            select(StudyGroup.name)
            .where(
                StudyGroup.is_active.is_(True),
                StudyGroup.name.icontains(query.strip().upper(), autoescape=True),
            )
            .order_by(StudyGroup.name)
            .limit(limit)
        )
        return list(await self.session.scalars(stmt))

    async def get_entries_snapshot(
        self, group_names: Sequence[str]
    ) -> dict[str, set[tuple[int, int, int, int, str, str, str | None, str | None, str | None]]]:
        stmt = (
            select(StudyGroup.name, ScheduleEntry)
            .join(ScheduleEntry)
            .where(StudyGroup.name.in_(group_names))
        )
        snapshot = {name: set() for name in group_names}
        for name, entry in await self.session.execute(stmt):
            snapshot[name].add((
                entry.week_number, entry.day_of_week, entry.lesson_number, entry.subgroup,
                entry.time_range, entry.subject, entry.auditorium, entry.teacher, entry.lesson_type,
            ))
        return snapshot

    async def get_day_schedule(
        self,
        *,
        group_name: str,
        week_number: int,
        day_of_week: int,
        subgroup: int = 0,
    ) -> Sequence[ScheduleEntry]:
        stmt = (
            select(ScheduleEntry)
            .join(StudyGroup)
            .where(
                StudyGroup.name == group_name,
                ScheduleEntry.week_number == week_number,
                ScheduleEntry.day_of_week == day_of_week,
            )
            .order_by(ScheduleEntry.lesson_number, ScheduleEntry.subgroup)
        )
        if subgroup in (1, 2):
            stmt = stmt.where(ScheduleEntry.subgroup.in_([0, subgroup]))
        rows = await self.session.scalars(stmt)
        return list(rows)

    async def get_week_schedule(
        self,
        *,
        group_name: str,
        week_number: int,
        subgroup: int = 0,
    ) -> Sequence[ScheduleEntry]:
        stmt = (
            select(ScheduleEntry)
            .join(StudyGroup)
            .where(
                StudyGroup.name == group_name,
                ScheduleEntry.week_number == week_number,
            )
            .order_by(
                ScheduleEntry.day_of_week,
                ScheduleEntry.lesson_number,
                ScheduleEntry.subgroup,
            )
        )
        if subgroup in (1, 2):
            stmt = stmt.where(ScheduleEntry.subgroup.in_([0, subgroup]))
        rows = await self.session.scalars(stmt)
        return list(rows)

    async def find_teacher_day_schedule(
        self, query: str, *, week_number: int, day_of_week: int
    ) -> list[tuple[ScheduleEntry, str]]:
        return await self.find_teacher_schedule(
            query, week_number=week_number, day_of_week=day_of_week
        )

    async def find_teacher_schedule(
        self, query: str, *, week_number: int, day_of_week: int | None = None
    ) -> list[tuple[ScheduleEntry, str]]:
        stmt = (
            select(ScheduleEntry, StudyGroup.name)
            .join(StudyGroup)
            .where(
                ScheduleEntry.week_number == week_number,
                ScheduleEntry.teacher.icontains(query.strip(), autoescape=True),
            )
            .order_by(ScheduleEntry.day_of_week, ScheduleEntry.lesson_number, StudyGroup.name)
        )
        if day_of_week is not None:
            stmt = stmt.where(ScheduleEntry.day_of_week == day_of_week)
        return [(entry, name) for entry, name in await self.session.execute(stmt)]

    async def count_schedule_stats(self) -> tuple[int, int]:
        groups = select(func.count()).select_from(StudyGroup).where(StudyGroup.is_active.is_(True))
        entries = select(func.count()).select_from(ScheduleEntry)
        result = await self.session.execute(
            select(groups.scalar_subquery(), entries.scalar_subquery())
        )
        group_count, entry_count = result.one()
        return group_count, entry_count

    async def replace_schedule_entries(
        self,
        lessons: Sequence[ParsedLessonDTO],
    ) -> tuple[int, int]:
        """Atomically upsert groups and replace their schedule entries.

        Returns (groups_count, entries_count).
        """
        if not lessons:
            return 0, 0

        group_meta: dict[str, tuple[str, int]] = {}
        for item in lessons:
            group_meta[item.group_name] = (item.stage, item.course)

        existing_groups_stmt = select(StudyGroup).where(
            StudyGroup.name.in_(list(group_meta.keys()))
        )
        existing_groups = {
            g.name: g for g in (await self.session.scalars(existing_groups_stmt))
        }

        for name, (stage, course) in group_meta.items():
            if name in existing_groups:
                grp = existing_groups[name]
                grp.stage = stage
                grp.course = course
                grp.is_active = True
            else:
                grp = StudyGroup(name=name, stage=stage, course=course, is_active=True)
                self.session.add(grp)
                existing_groups[name] = grp

        await self.session.flush()

        target_group_ids = [g.id for g in existing_groups.values()]
        await self.session.execute(
            delete(ScheduleEntry).where(ScheduleEntry.group_id.in_(target_group_ids))
        )

        # Deduplicate by unique slot key in case PDF has repeated rows
        unique_entries: dict[tuple[int, int, int, int, int], ScheduleEntry] = {}
        for item in lessons:
            group_id = existing_groups[item.group_name].id
            key = (
                group_id,
                item.week_number,
                item.day_of_week,
                item.lesson_number,
                item.subgroup,
            )
            unique_entries[key] = ScheduleEntry(
                group_id=group_id,
                week_number=item.week_number,
                day_of_week=item.day_of_week,
                lesson_number=item.lesson_number,
                subgroup=item.subgroup,
                time_range=item.time_range,
                subject=item.subject,
                lesson_type=item.lesson_type,
                auditorium=item.auditorium,
                teacher=item.teacher,
            )

        self.session.add_all(unique_entries.values())
        await self.session.commit()
        return len(existing_groups), len(unique_entries)


class ReportRepository:
    """Async data-access methods for error reports."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        user_id: int,
        username: str | None,
        group_name: str,
        day_name: str,
    ) -> Report:
        report = Report(
            user_id=user_id,
            username=username,
            group_name=group_name,
            day_name=day_name,
        )
        self.session.add(report)
        await self.session.commit()
        return report


class ChatBindingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def bind_chat(self, chat_id: int, group_name: str) -> None:
        await self.session.merge(ChatBinding(chat_id=chat_id, group_name=group_name))
        await self.session.commit()

    async def get_chat_group(self, chat_id: int) -> str | None:
        binding = await self.session.get(ChatBinding, chat_id)
        return binding.group_name if binding else None

    async def unbind_chat(self, chat_id: int) -> bool:
        binding = await self.session.get(ChatBinding, chat_id)
        if binding is None:
            return False
        await self.session.delete(binding)
        await self.session.commit()
        return True


class NoteRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _find(
        self, user_id: int, group_name: str, subject: str, is_shared: bool
    ) -> LessonNote | None:
        stmt = select(LessonNote).filter_by(
            group_name=group_name, subject=subject, is_shared=is_shared
        )
        if not is_shared:
            stmt = stmt.filter_by(user_id=user_id)
        return await self.session.scalar(stmt)

    async def upsert_note(
        self, user_id: int, group_name: str, subject: str, note_text: str,
        is_shared: bool = False,
    ) -> None:
        note = await self._find(user_id, group_name, subject, is_shared)
        if note is None:
            note = LessonNote(
                user_id=user_id, group_name=group_name, subject=subject, is_shared=is_shared
            )
            self.session.add(note)
        note.note_text = note_text
        await self.session.commit()

    async def delete_note(
        self, user_id: int, group_name: str, subject: str, is_shared: bool = False
    ) -> bool:
        note = await self._find(user_id, group_name, subject, is_shared)
        if note is None:
            return False
        await self.session.delete(note)
        await self.session.commit()
        return True

    async def list_shared_notes(self, group_name: str) -> dict[str, str]:
        stmt = (
            select(LessonNote.subject, LessonNote.note_text)
            .filter_by(group_name=group_name, is_shared=True)
            .order_by(LessonNote.subject)
        )
        return dict((await self.session.execute(stmt)).all())

    async def list_notes_for_group(self, user_id: int, group_name: str) -> dict[str, str]:
        shared = await self.list_shared_notes(group_name)
        notes = {key: f"📌 Староста: {body}" for key, body in shared.items()}
        stmt = (
            select(LessonNote.subject, LessonNote.note_text)
            .filter_by(user_id=user_id, group_name=group_name, is_shared=False)
            .order_by(LessonNote.subject)
        )
        for subject, body in await self.session.execute(stmt):
            notes[subject] = f"{notes[subject]}\n{body}" if subject in notes else body
        return notes


@dataclass(frozen=True, slots=True)
class ParsedSessionDTO:
    group_name: str
    kind: str
    event_date: str
    event_time: str
    subject: str
    teacher: str | None = None
    auditorium: str | None = None


class SessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def replace_session_entries(self, entries: Sequence[ParsedSessionDTO]) -> int:
        await self.session.execute(delete(SessionEntry))
        self.session.add_all(SessionEntry(**asdict(entry)) for entry in entries)
        await self.session.commit()
        return len(entries)

    async def get_group_session(self, group_name: str) -> list[SessionEntry]:
        group = group_name.strip().upper().replace("-", "").replace(" ", "")
        query = select(SessionEntry).where(
            SessionEntry.group_name.in_([group, f"{group[:-3]}-{group[-3:]}"])
        )
        rows = await self.session.scalars(query)
        return sorted(
            rows,
            key=lambda row: (datetime.strptime(row.event_date, "%d.%m.%Y"), row.event_time),
        )
