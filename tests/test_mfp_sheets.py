from dataclasses import dataclass
from datetime import datetime
import importlib
import sys
import types


@dataclass
class FakeCell:
    value: str
    row: int
    col: int


class FakeWorksheet:
    def __init__(self, rows):
        self._rows = rows
        self.rows = len(rows)
        self.cols = max(len(row) for row in rows)
        self.updated = []

    def get_row(self, index, returnas="cell", include_tailing_empty=False):
        values = self._rows[index - 1]
        return [
            FakeCell(value=value, row=index, col=column)
            for column, value in enumerate(values, start=1)
            if value not in (None, "")
        ]

    def get_col(self, index, returnas="cell", include_tailing_empty=False):
        return [
            FakeCell(value=row[index - 1], row=row_index, col=index)
            for row_index, row in enumerate(self._rows, start=1)
            if len(row) >= index and row[index - 1] not in (None, "")
        ]

    def update_values(self, start, values):
        self.updated.append((start, values))


def load_module():
    sys.modules.pop("src.mfp_sheets", None)

    fake_pygsheets = types.ModuleType("pygsheets")
    fake_pygsheets.Worksheet = FakeWorksheet
    fake_pygsheets.Cell = FakeCell
    fake_pygsheets.authorize = lambda: None
    sys.modules["pygsheets"] = fake_pygsheets

    fake_myfitnesspal = types.ModuleType("myfitnesspal")
    fake_myfitnesspal.Client = object
    fake_myfitnesspal.day = types.SimpleNamespace(Day=object)
    sys.modules["myfitnesspal"] = fake_myfitnesspal

    return importlib.import_module("src.mfp_sheets")


def test_get_header_mapping_detects_date_row_and_aliases():
    module = load_module()
    sheet = FakeWorksheet(
        [
            ["Summary", "Ignore me"],
            ["Date", "Intake (kJ)", "Carbs (g)", "Goal", "Exercise", "Weight", "Notes"],
        ]
    )

    mapping, row_length, header_row_index = module._get_header_mapping(sheet)

    assert row_length == 7
    assert header_row_index == 2
    assert mapping["date"] == 0
    assert mapping["kilojoules"] == 1
    assert mapping["carbohydrates"] == 2
    assert mapping["goal"] == 3
    assert mapping["exercise"] == 4
    assert mapping["weight"] == 5
    assert mapping["notes"] == 6


def test_update_sheet_from_mfp_writes_supported_extra_fields():
    module = load_module()
    target_day = datetime(2024, 1, 2)
    sheet = FakeWorksheet(
        [
            ["Date", "Intake (kJ)", "Carbs (g)", "Goal", "Exercise", "Weight", "Notes"],
            ["2024-01-01"],
        ]
    )

    exercise = types.SimpleNamespace(
        entries=[
            types.SimpleNamespace(
                nutrition_information={"kilojoules burned": 120.0}
            ),
            types.SimpleNamespace(nutrition_information={"kilojoules burned": 30.0}),
        ]
    )
    mfp_day = types.SimpleNamespace(
        totals={"kilojoules": 900, "carbohydrates": 42},
        goals={"kilojoules": 1200},
        notes="Strong session",
        exercises=[exercise],
    )

    class FakeClient:
        def get_date(self, day, username=None):
            assert day == target_day
            assert username == "demo-user"
            return mfp_day

        def get_measurements(self, lower_bound):
            assert lower_bound.isoformat() == "2024-01-01"
            return {target_day.date(): 81.4}

    module._date_range = lambda start, end=None: [target_day]

    module.update_sheet_from_mfp("demo-user", FakeClient(), sheet)

    assert sheet.updated == [
        (
            (3, 1),
            [["2024-01-02", 900, 42, 1200, 150.0, 81.4, "Strong session"]],
        )
    ]
