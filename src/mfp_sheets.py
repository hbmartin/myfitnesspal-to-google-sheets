#!/usr/bin/env python3

import re
import sys
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import myfitnesspal  # type: ignore
import pygsheets  # type: ignore
from pygsheets import Cell

DATE_FORMAT = "%Y-%m-%d"
HEADER_SEARCH_ROWS = 5
HEADER_ALIASES = {
    "intake": "kilojoules",
    "carbs": "carbohydrates",
}


def _date_range(start: datetime, end: Optional[datetime] = None) -> List[datetime]:
    if end is None:
        end = datetime.today()
    return [datetime.fromordinal(i) for i in range(start.toordinal(), end.toordinal())]


def _get_col(sheet: pygsheets.Worksheet, index: int) -> List[Cell]:
    """Get column number `index` from the worksheet `sheet`.
    Returns:
        list[pygsheets.Cell]: A list of references to the cells in the column,
            excluding empty cells at the end.
    """
    return sheet.get_col(index, returnas="cell", include_tailing_empty=False)


def _get_row(sheet: pygsheets.Worksheet, index: int) -> List[Cell]:
    """Get row number `index` from the worksheet `sheet`.
    Returns:
        list[pygsheets.Cell]: A list of references to the cells in the row, excluding
            empty cells at the end.
    """
    return sheet.get_row(index, returnas="cell", include_tailing_empty=False)


def _normalize_header(value: str) -> Optional[str]:
    header = value.strip().lower()
    if not header:
        return None

    match = re.match(r"[a-z0-9]+", header)
    if match is None:
        return None

    normalized = match.group()
    return HEADER_ALIASES.get(normalized, normalized)


def _get_header_mapping(sheet: pygsheets.Worksheet) -> Tuple[Dict[str, int], int, int]:
    """Calculate a mapping of supported headers to zero-based column indexes."""
    for row_index in range(1, HEADER_SEARCH_ROWS + 1):
        header_row = _get_row(sheet, row_index)
        if not header_row:
            continue

        first_header = _normalize_header(header_row[0].value)
        if first_header != "date":
            continue

        mapping = {}
        for cell in header_row:
            normalized = _normalize_header(cell.value)
            if normalized is None:
                continue
            mapping[normalized] = cell.col - 1
        return mapping, len(header_row), row_index

    raise ValueError("Could not find a header row whose first cell is 'Date'")


def _get_last_logged_date(
    sheet: pygsheets.Worksheet, header_row_index: int
) -> Tuple[int, datetime]:
    for cell in reversed(_get_col(sheet, 1)):
        if cell.row <= header_row_index:
            continue

        try:
            return cell.row, datetime.strptime(cell.value, DATE_FORMAT)
        except ValueError:
            continue

    raise ValueError("Could not find an existing date below the header row")


def _normalize_nutrient_name(name: str) -> Optional[str]:
    return _normalize_header(name)


def _get_exercise_for_day(mfp_day: Any) -> Optional[float]:
    total_burned = 0.0
    found_exercise = False

    for exercise in getattr(mfp_day, "exercises", []):
        for entry in getattr(exercise, "entries", []):
            nutrition_information = getattr(entry, "nutrition_information", {})
            burned = nutrition_information.get("kilojoules burned")
            if burned is None:
                continue
            total_burned += burned
            found_exercise = True

    if not found_exercise:
        return None
    return total_burned


def _build_row_values(
    day: datetime,
    mfp_day: Any,
    header_mapping: Dict[str, int],
    row_length: int,
    weights: Dict[date, Any],
) -> List[Any]:
    values: List[Any] = [None] * row_length
    values[header_mapping["date"]] = day.strftime(DATE_FORMAT)

    totals = getattr(mfp_day, "totals", {}) or {}
    for nutrient, amount in totals.items():
        normalized_nutrient = _normalize_nutrient_name(nutrient)
        if normalized_nutrient is None or normalized_nutrient not in header_mapping:
            continue
        values[header_mapping[normalized_nutrient]] = amount

    if "exercise" in header_mapping:
        exercise = _get_exercise_for_day(mfp_day)
        if exercise is not None:
            values[header_mapping["exercise"]] = exercise

    if "goal" in header_mapping:
        goals = getattr(mfp_day, "goals", {}) or {}
        goal = goals.get("kilojoules")
        if goal is not None:
            values[header_mapping["goal"]] = goal

    if "notes" in header_mapping:
        notes = getattr(mfp_day, "notes", None)
        if notes:
            values[header_mapping["notes"]] = str(notes)

    if "weight" in header_mapping:
        weight = weights.get(day.date())
        if weight is not None:
            values[header_mapping["weight"]] = weight

    return values


def update_sheet_from_mfp(
    username: str, mfp_client: myfitnesspal.Client, wks: pygsheets.Worksheet
):
    header_mapping, row_length, header_row_index = _get_header_mapping(wks)
    row, last_date = _get_last_logged_date(wks, header_row_index)

    weights: Dict[date, Any] = {}
    if "weight" in header_mapping:
        print("Fetching weights...")
        weights = mfp_client.get_measurements(lower_bound=last_date.date())

    for day in _date_range(last_date + timedelta(days=1)):
        row += 1
        print("Updating", day.date())
        mfp_day = mfp_client.get_date(day, username=username)
        if not getattr(mfp_day, "totals", {}):
            print(f"Warning: no totals for {day.date()}")

        values = _build_row_values(day, mfp_day, header_mapping, row_length, weights)
        wks.update_values((row, 1), [values])


def main():
    try:
        username = sys.argv[1]
    except IndexError:
        print("Supply username as first argument")
        sys.exit()
    print("Connecting to MyFitnessPal...")
    mfp_client = myfitnesspal.Client(username)
    gs_client = pygsheets.authorize()
    print("Opening spreadsheet...")
    # TODO: detect if sheet exists
    sheet = gs_client.open("MFP/" + username)[0]
    update_sheet_from_mfp(username, mfp_client, sheet)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Exiting")
