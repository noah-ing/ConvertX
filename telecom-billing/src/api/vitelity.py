"""
Vitelity API Client

Documentation: https://apihelp.vitelity.net/
V2 API: https://docs.vitelity.net/

Vitelity provides CDR (Call Detail Records) data via their API.
Key endpoint: cdrlist - returns all CDR records for a date range.
"""

import httpx
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, date
from typing import Optional
from decimal import Decimal
import hashlib
import json


@dataclass
class VitelityCDR:
    """Represents a single Call Detail Record from Vitelity."""

    call_id: str
    call_datetime: datetime
    source_number: str
    destination_number: str
    duration_seconds: int
    billable_seconds: int
    disposition: str
    account_code: Optional[str]
    direction: str  # 'inbound' or 'outbound'
    rate: Optional[Decimal]
    cost: Optional[Decimal]
    raw_data: dict


class VitelityClient:
    """
    Client for Vitelity's API.

    Handles authentication and CDR retrieval for billing automation.
    """

    def __init__(
        self,
        login: str,
        password: str,
        api_url: str = "https://api.vitelity.net/api.php",
    ):
        """
        Initialize Vitelity client.

        Args:
            login: Vitelity API username
            password: Vitelity API password
            api_url: API endpoint (default is production)
        """
        self.login = login
        self.password = password
        self.api_url = api_url
        self._client = httpx.Client(timeout=120.0)  # CDR pulls can be slow

    def _make_request(self, cmd: str, **params) -> str:
        """Make an authenticated request to the Vitelity API."""
        request_params = {
            "login": self.login,
            "pass": self.password,
            "cmd": cmd,
            **params,
        }

        response = self._client.get(self.api_url, params=request_params)
        response.raise_for_status()
        return response.text

    def check_balance(self) -> Decimal:
        """
        Check current account balance.

        Returns:
            Current balance as Decimal
        """
        response = self._make_request("balance")
        # Response format: <response><balance>123.45</balance></response>
        root = ET.fromstring(response)
        balance_elem = root.find(".//balance")
        if balance_elem is not None and balance_elem.text:
            return Decimal(balance_elem.text)
        return Decimal("0")

    def get_cdr_records(
        self,
        start_date: date,
        end_date: date,
        subaccount: Optional[str] = None,
    ) -> list[VitelityCDR]:
        """
        Retrieve CDR records for a date range.

        This is the primary method for billing automation - pulls all
        call records that need to be billed.

        Args:
            start_date: Start of billing period
            end_date: End of billing period
            subaccount: Optional subaccount filter

        Returns:
            List of CDR records
        """
        params = {
            "startdate": start_date.strftime("%Y-%m-%d"),
            "enddate": end_date.strftime("%Y-%m-%d"),
        }

        if subaccount:
            params["subaccount"] = subaccount

        response = self._make_request("cdrlist", **params)

        # Parse XML response
        records = []
        root = ET.fromstring(response)

        for cdr_elem in root.findall(".//cdr"):
            raw_data = {child.tag: child.text for child in cdr_elem}

            # Parse datetime
            call_datetime = datetime.strptime(
                raw_data.get("calldate", ""), "%Y-%m-%d %H:%M:%S"
            )

            # Parse numeric fields
            duration = int(raw_data.get("duration", 0))
            billsec = int(raw_data.get("billsec", 0))

            # Parse rate/cost if available
            rate = None
            cost = None
            if raw_data.get("rate"):
                rate = Decimal(raw_data["rate"])
            if raw_data.get("cost"):
                cost = Decimal(raw_data["cost"])

            # Generate unique ID for deduplication
            call_id = raw_data.get("uniqueid") or hashlib.md5(
                f"{call_datetime}{raw_data.get('src')}{raw_data.get('dst')}{duration}".encode()
            ).hexdigest()

            # Determine direction from channel info or other fields
            direction = "outbound"  # Default
            if raw_data.get("dcontext", "").lower() in ["from-trunk", "from-pstn"]:
                direction = "inbound"

            record = VitelityCDR(
                call_id=call_id,
                call_datetime=call_datetime,
                source_number=self._normalize_number(raw_data.get("src", "")),
                destination_number=self._normalize_number(raw_data.get("dst", "")),
                duration_seconds=duration,
                billable_seconds=billsec,
                disposition=raw_data.get("disposition", "UNKNOWN").upper(),
                account_code=raw_data.get("accountcode"),
                direction=direction,
                rate=rate,
                cost=cost,
                raw_data=raw_data,
            )
            records.append(record)

        return records

    def get_subaccounts(self) -> list[dict]:
        """Get list of subaccounts for multi-client setups."""
        response = self._make_request("subaccounts")
        root = ET.fromstring(response)

        accounts = []
        for acct in root.findall(".//subaccount"):
            accounts.append({
                "id": acct.findtext("id"),
                "name": acct.findtext("name"),
                "balance": Decimal(acct.findtext("balance", "0")),
            })
        return accounts

    def _normalize_number(self, number: str) -> str:
        """
        Normalize phone number to consistent format.
        Strips non-digits and ensures 10 or 11 digit format.
        """
        if not number:
            return ""

        # Remove non-digits
        digits = "".join(c for c in number if c.isdigit())

        # Handle common formats
        if len(digits) == 11 and digits.startswith("1"):
            return digits  # Keep +1 prefix
        elif len(digits) == 10:
            return "1" + digits  # Add +1 prefix
        else:
            return digits  # Return as-is for international/special

    def close(self):
        """Close the HTTP client."""
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


# Async version for high-performance scenarios
class AsyncVitelityClient:
    """Async version of VitelityClient for concurrent operations."""

    def __init__(
        self,
        login: str,
        password: str,
        api_url: str = "https://api.vitelity.net/api.php",
    ):
        self.login = login
        self.password = password
        self.api_url = api_url
        self._client = httpx.AsyncClient(timeout=120.0)

    async def _make_request(self, cmd: str, **params) -> str:
        request_params = {
            "login": self.login,
            "pass": self.password,
            "cmd": cmd,
            **params,
        }

        response = await self._client.get(self.api_url, params=request_params)
        response.raise_for_status()
        return response.text

    async def get_cdr_records(
        self,
        start_date: date,
        end_date: date,
        subaccount: Optional[str] = None,
    ) -> list[VitelityCDR]:
        """Async version of get_cdr_records."""
        params = {
            "startdate": start_date.strftime("%Y-%m-%d"),
            "enddate": end_date.strftime("%Y-%m-%d"),
        }

        if subaccount:
            params["subaccount"] = subaccount

        response = await self._make_request("cdrlist", **params)

        # Parse same as sync version
        records = []
        root = ET.fromstring(response)

        for cdr_elem in root.findall(".//cdr"):
            raw_data = {child.tag: child.text for child in cdr_elem}

            call_datetime = datetime.strptime(
                raw_data.get("calldate", ""), "%Y-%m-%d %H:%M:%S"
            )

            duration = int(raw_data.get("duration", 0))
            billsec = int(raw_data.get("billsec", 0))

            rate = Decimal(raw_data["rate"]) if raw_data.get("rate") else None
            cost = Decimal(raw_data["cost"]) if raw_data.get("cost") else None

            call_id = raw_data.get("uniqueid") or hashlib.md5(
                f"{call_datetime}{raw_data.get('src')}{raw_data.get('dst')}{duration}".encode()
            ).hexdigest()

            direction = "outbound"
            if raw_data.get("dcontext", "").lower() in ["from-trunk", "from-pstn"]:
                direction = "inbound"

            record = VitelityCDR(
                call_id=call_id,
                call_datetime=call_datetime,
                source_number=VitelityClient._normalize_number(None, raw_data.get("src", "")),
                destination_number=VitelityClient._normalize_number(None, raw_data.get("dst", "")),
                duration_seconds=duration,
                billable_seconds=billsec,
                disposition=raw_data.get("disposition", "UNKNOWN").upper(),
                account_code=raw_data.get("accountcode"),
                direction=direction,
                rate=rate,
                cost=cost,
                raw_data=raw_data,
            )
            records.append(record)

        return records

    async def close(self):
        await self._client.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()
