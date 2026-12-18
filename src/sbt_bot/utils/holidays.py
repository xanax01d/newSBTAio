from datetime import date

BY_HOLIDAYS: dict[tuple[int, int], str] = {
    (1, 1): "Новый год",
    (1, 2): "Новый год",
    (1, 7): "Рождество Христово",
    (3, 8): "День женщин",
    (5, 1): "Праздник труда",
    (5, 9): "День Победы",
    (7, 3): "День Независимости",
    (11, 7): "День Октябрьской революции",
    (12, 25): "Рождество Христово",
}

BY_TRANSFERS: dict[date, int] = {
    date(2026, 4, 25): 0,  # Monday, April 20
}


def get_holiday_or_transfer(target_date: date) -> tuple[str | None, int | None]:
    override = BY_TRANSFERS.get(target_date)
    if override is not None:
        return "Перенос рабочего дня.", override
    return BY_HOLIDAYS.get((target_date.month, target_date.day)), None
