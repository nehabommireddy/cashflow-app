# --- ScenarioChange (proposed by Neha; paste into the team's models.py, adjust to match SCHEMA.md) ---

import datetime as dt
from typing import Literal, Optional

from pydantic import BaseModel, Field


class ScenarioChange(BaseModel):
    """One 'what if' change to apply to the cash flow forecast."""

    type: Literal["late_payment", "one_time_expense"] = Field(
        description="Which kind of change this is."
    )
    description: str = Field(
        description="Short human-readable summary, e.g. 'Acme pays invoice INV-104 30 days late'."
    )

    # late_payment fields
    client: Optional[str] = Field(None, description="Client name, for late_payment.")
    invoice_id: Optional[str] = Field(None, description="Invoice affected, for late_payment.")
    days_late: Optional[int] = Field(None, description="How many days late, for late_payment.")

    # one_time_expense fields
    amount: Optional[float] = Field(
        None, description="Expense amount in dollars (positive number), for one_time_expense."
    )
    date: Optional[dt.date] = Field(
        None, description="Date the expense hits the account (YYYY-MM-DD), for one_time_expense."
    )