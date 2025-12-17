"""
SkySwitch API Client

Documentation: https://developers.skyswitch.com/docs/getting-started
API Type: RESTful JSON with OAuth2 authentication

SkySwitch provides usage data and CDRs through their API.
They also integrate with Rev.io for billing services.
"""

import httpx
from dataclasses import dataclass
from datetime import datetime, date
from typing import Optional
from decimal import Decimal
import hashlib
import base64


@dataclass
class SkySwitchCDR:
    """Represents a single Call Detail Record from SkySwitch."""

    call_id: str
    call_datetime: datetime
    source_number: str
    destination_number: str
    duration_seconds: int
    billable_seconds: int
    disposition: str
    account_id: Optional[str]
    tenant_id: Optional[str]
    direction: str  # 'inbound' or 'outbound'
    call_type: str  # 'local', 'long_distance', 'toll_free', etc.
    rate: Optional[Decimal]
    cost: Optional[Decimal]
    raw_data: dict


class SkySwitchClient:
    """
    Client for SkySwitch's REST API.

    Uses OAuth2 for authentication.
    """

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        tenant_id: str,
        api_url: str = "https://api.skyswitch.com/v1",
        auth_url: str = "https://auth.skyswitch.com/oauth2/token",
    ):
        """
        Initialize SkySwitch client.

        Args:
            client_id: OAuth2 client ID
            client_secret: OAuth2 client secret
            tenant_id: SkySwitch tenant ID
            api_url: API endpoint
            auth_url: OAuth2 token endpoint
        """
        self.client_id = client_id
        self.client_secret = client_secret
        self.tenant_id = tenant_id
        self.api_url = api_url
        self.auth_url = auth_url

        self._client = httpx.Client(timeout=120.0)
        self._access_token: Optional[str] = None
        self._token_expires: Optional[datetime] = None

    def _get_access_token(self) -> str:
        """Get or refresh OAuth2 access token."""
        if self._access_token and self._token_expires:
            if datetime.now() < self._token_expires:
                return self._access_token

        # Request new token
        auth_header = base64.b64encode(
            f"{self.client_id}:{self.client_secret}".encode()
        ).decode()

        response = self._client.post(
            self.auth_url,
            headers={
                "Authorization": f"Basic {auth_header}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "grant_type": "client_credentials",
                "scope": "cdr:read usage:read",
            },
        )
        response.raise_for_status()
        data = response.json()

        self._access_token = data["access_token"]
        # Set expiry with 60-second buffer
        expires_in = data.get("expires_in", 3600) - 60
        self._token_expires = datetime.now().replace(
            second=datetime.now().second + expires_in
        )

        return self._access_token

    def _make_request(
        self,
        method: str,
        endpoint: str,
        params: Optional[dict] = None,
        json_data: Optional[dict] = None,
    ) -> dict:
        """Make an authenticated request to the SkySwitch API."""
        token = self._get_access_token()

        url = f"{self.api_url}/{endpoint.lstrip('/')}"
        response = self._client.request(
            method,
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "X-Tenant-ID": self.tenant_id,
            },
            params=params,
            json=json_data,
        )
        response.raise_for_status()
        return response.json()

    def get_cdr_records(
        self,
        start_date: date,
        end_date: date,
        account_id: Optional[str] = None,
        page_size: int = 1000,
    ) -> list[SkySwitchCDR]:
        """
        Retrieve CDR records for a date range.

        Handles pagination automatically for large datasets.

        Args:
            start_date: Start of billing period
            end_date: End of billing period
            account_id: Optional account filter
            page_size: Records per page (max 1000)

        Returns:
            List of CDR records
        """
        all_records = []
        page = 1
        has_more = True

        while has_more:
            params = {
                "startDate": start_date.isoformat(),
                "endDate": end_date.isoformat(),
                "pageSize": page_size,
                "page": page,
            }

            if account_id:
                params["accountId"] = account_id

            response = self._make_request("GET", "/cdr/records", params=params)

            records = response.get("records", [])
            pagination = response.get("pagination", {})

            for record in records:
                cdr = self._parse_cdr(record)
                all_records.append(cdr)

            # Check for more pages
            has_more = pagination.get("hasMore", False)
            page += 1

            # Safety limit
            if page > 100:
                break

        return all_records

    def _parse_cdr(self, record: dict) -> SkySwitchCDR:
        """Parse a raw CDR record into SkySwitchCDR object."""
        # Parse datetime
        call_datetime = datetime.fromisoformat(
            record.get("callStart", "").replace("Z", "+00:00")
        )

        # Calculate durations
        duration = int(record.get("durationSeconds", 0))
        billable = int(record.get("billableSeconds", duration))

        # Parse rate/cost
        rate = None
        cost = None
        if record.get("rate"):
            rate = Decimal(str(record["rate"]))
        if record.get("cost"):
            cost = Decimal(str(record["cost"]))

        # Generate unique ID
        call_id = record.get("callId") or hashlib.md5(
            f"{call_datetime}{record.get('from')}{record.get('to')}{duration}".encode()
        ).hexdigest()

        return SkySwitchCDR(
            call_id=call_id,
            call_datetime=call_datetime,
            source_number=self._normalize_number(record.get("from", "")),
            destination_number=self._normalize_number(record.get("to", "")),
            duration_seconds=duration,
            billable_seconds=billable,
            disposition=record.get("disposition", "UNKNOWN").upper(),
            account_id=record.get("accountId"),
            tenant_id=record.get("tenantId"),
            direction=record.get("direction", "outbound").lower(),
            call_type=record.get("callType", "long_distance"),
            rate=rate,
            cost=cost,
            raw_data=record,
        )

    def get_usage_summary(
        self, start_date: date, end_date: date, account_id: Optional[str] = None
    ) -> dict:
        """
        Get usage summary for a date range.

        Returns aggregated data - useful for quick billing overview.
        """
        params = {
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
        }
        if account_id:
            params["accountId"] = account_id

        return self._make_request("GET", "/usage/summary", params=params)

    def get_accounts(self) -> list[dict]:
        """Get list of accounts/customers."""
        response = self._make_request("GET", "/accounts")
        return response.get("accounts", [])

    def _normalize_number(self, number: str) -> str:
        """Normalize phone number to consistent format."""
        if not number:
            return ""

        # Remove non-digits except +
        digits = "".join(c for c in number if c.isdigit())

        if len(digits) == 11 and digits.startswith("1"):
            return digits
        elif len(digits) == 10:
            return "1" + digits
        else:
            return digits

    def close(self):
        """Close the HTTP client."""
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


# Async version
class AsyncSkySwitchClient:
    """Async version of SkySwitchClient for concurrent operations."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        tenant_id: str,
        api_url: str = "https://api.skyswitch.com/v1",
        auth_url: str = "https://auth.skyswitch.com/oauth2/token",
    ):
        self.client_id = client_id
        self.client_secret = client_secret
        self.tenant_id = tenant_id
        self.api_url = api_url
        self.auth_url = auth_url

        self._client = httpx.AsyncClient(timeout=120.0)
        self._access_token: Optional[str] = None
        self._token_expires: Optional[datetime] = None

    async def _get_access_token(self) -> str:
        """Get or refresh OAuth2 access token."""
        if self._access_token and self._token_expires:
            if datetime.now() < self._token_expires:
                return self._access_token

        auth_header = base64.b64encode(
            f"{self.client_id}:{self.client_secret}".encode()
        ).decode()

        response = await self._client.post(
            self.auth_url,
            headers={
                "Authorization": f"Basic {auth_header}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "grant_type": "client_credentials",
                "scope": "cdr:read usage:read",
            },
        )
        response.raise_for_status()
        data = response.json()

        self._access_token = data["access_token"]
        expires_in = data.get("expires_in", 3600) - 60
        self._token_expires = datetime.now().replace(
            second=datetime.now().second + expires_in
        )

        return self._access_token

    async def _make_request(
        self,
        method: str,
        endpoint: str,
        params: Optional[dict] = None,
        json_data: Optional[dict] = None,
    ) -> dict:
        """Make an authenticated request to the SkySwitch API."""
        token = await self._get_access_token()

        url = f"{self.api_url}/{endpoint.lstrip('/')}"
        response = await self._client.request(
            method,
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "X-Tenant-ID": self.tenant_id,
            },
            params=params,
            json=json_data,
        )
        response.raise_for_status()
        return response.json()

    async def get_cdr_records(
        self,
        start_date: date,
        end_date: date,
        account_id: Optional[str] = None,
        page_size: int = 1000,
    ) -> list[SkySwitchCDR]:
        """Async version of get_cdr_records."""
        all_records = []
        page = 1
        has_more = True

        while has_more:
            params = {
                "startDate": start_date.isoformat(),
                "endDate": end_date.isoformat(),
                "pageSize": page_size,
                "page": page,
            }

            if account_id:
                params["accountId"] = account_id

            response = await self._make_request("GET", "/cdr/records", params=params)

            records = response.get("records", [])
            pagination = response.get("pagination", {})

            for record in records:
                cdr = SkySwitchClient._parse_cdr(None, record)
                all_records.append(cdr)

            has_more = pagination.get("hasMore", False)
            page += 1

            if page > 100:
                break

        return all_records

    async def close(self):
        await self._client.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()
