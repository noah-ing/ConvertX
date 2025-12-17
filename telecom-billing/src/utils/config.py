"""
Configuration Management

Loads configuration from YAML files and environment variables.
"""

import os
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Optional
import yaml

from pydantic import BaseModel
from pydantic_settings import BaseSettings


class VitelityConfig(BaseModel):
    """Vitelity API configuration."""

    enabled: bool = True
    api_url: str = "https://api.vitelity.net/api.php"
    login: str = ""
    password: str = ""


class SkySwitchConfig(BaseModel):
    """SkySwitch API configuration."""

    enabled: bool = True
    api_url: str = "https://api.skyswitch.com/v1"
    auth_url: str = "https://auth.skyswitch.com/oauth2/token"
    client_id: str = ""
    client_secret: str = ""
    tenant_id: str = ""


class RateConfig(BaseModel):
    """Rate configuration."""

    rate_per_minute: Decimal = Decimal("0")
    minimum_charge: Decimal = Decimal("0")
    billing_increment: int = 6


class ClientConfig(BaseModel):
    """Client-specific configuration."""

    name: str
    account_id: str
    rates: dict[str, RateConfig] = field(default_factory=dict)
    minimum_monthly_charge: Decimal = Decimal("0")
    volume_discounts: list[dict] = field(default_factory=list)
    ratio_rules: list[dict] = field(default_factory=list)
    billing_email: Optional[str] = None
    billing_address: Optional[str] = None


class BillingConfig(BaseSettings):
    """Main configuration loaded from environment."""

    # Database
    database_path: str = "./data/billing.duckdb"

    # Vitelity credentials (from environment)
    vitelity_login: str = ""
    vitelity_password: str = ""

    # SkySwitch credentials (from environment)
    skyswitch_client_id: str = ""
    skyswitch_client_secret: str = ""
    skyswitch_tenant_id: str = ""

    # Company info for invoices
    company_name: str = "Your Company"
    company_address: str = ""
    company_phone: str = ""

    # Output settings
    output_directory: str = "./output"

    class Config:
        env_file = ".env"
        env_prefix = "BILLING_"


@dataclass
class FullConfig:
    """Complete configuration combining env and YAML."""

    env: BillingConfig
    default_rates: dict[str, RateConfig]
    clients: dict[str, ClientConfig]
    vitelity: VitelityConfig
    skyswitch: SkySwitchConfig
    fcc_safe_harbor: dict
    jurisdiction: dict
    reporting: dict


def load_config(config_path: Optional[Path] = None) -> FullConfig:
    """
    Load configuration from YAML file and environment.

    Args:
        config_path: Path to YAML config file

    Returns:
        Complete configuration object
    """
    # Load environment config
    env_config = BillingConfig()

    # Load YAML config
    if config_path is None:
        config_path = Path(__file__).parent.parent.parent / "config" / "billing_config.yaml"

    yaml_config = {}
    if config_path.exists():
        with open(config_path) as f:
            yaml_config = yaml.safe_load(f) or {}

    # Parse default rates
    default_rates_raw = yaml_config.get("default_rates", {})
    default_rates = {}
    for key in ["interstate", "intrastate", "international", "toll_free"]:
        rate_cfg = default_rates_raw.get(key, {})
        default_rates[key] = RateConfig(
            rate_per_minute=Decimal(str(rate_cfg.get("rate_per_minute", 0))),
            minimum_charge=Decimal(str(rate_cfg.get("minimum_charge", 0))),
            billing_increment=rate_cfg.get("billing_increment", 6),
        )

    # Parse clients
    clients = {}
    for client_key, client_cfg in yaml_config.get("clients", {}).items():
        # Parse client rates
        client_rates = {}
        for rate_key, rate_cfg in client_cfg.get("rates", {}).items():
            if isinstance(rate_cfg, dict):
                client_rates[rate_key] = RateConfig(
                    rate_per_minute=Decimal(str(rate_cfg.get("rate_per_minute", 0))),
                    minimum_charge=Decimal(str(rate_cfg.get("minimum_charge", 0))),
                    billing_increment=rate_cfg.get("billing_increment", 6),
                )

        clients[client_key] = ClientConfig(
            name=client_cfg.get("name", client_key),
            account_id=client_cfg.get("account_id", client_key),
            rates=client_rates,
            minimum_monthly_charge=Decimal(
                str(client_cfg.get("billing", {}).get("minimum_monthly_charge", 0))
            ),
            volume_discounts=client_cfg.get("billing", {}).get("volume_discounts", []),
            ratio_rules=client_cfg.get("billing", {}).get("ratio_rules", []),
            billing_email=client_cfg.get("contact", {}).get("email"),
            billing_address=client_cfg.get("contact", {}).get("address"),
        )

    # Parse data source configs
    ds_config = yaml_config.get("data_sources", {})

    vitelity_cfg = ds_config.get("vitelity", {})
    vitelity = VitelityConfig(
        enabled=vitelity_cfg.get("enabled", True),
        api_url=vitelity_cfg.get("api_url", "https://api.vitelity.net/api.php"),
        login=env_config.vitelity_login,
        password=env_config.vitelity_password,
    )

    skyswitch_cfg = ds_config.get("skyswitch", {})
    skyswitch = SkySwitchConfig(
        enabled=skyswitch_cfg.get("enabled", True),
        api_url=skyswitch_cfg.get("api_url", "https://api.skyswitch.com/v1"),
        client_id=env_config.skyswitch_client_id,
        client_secret=env_config.skyswitch_client_secret,
        tenant_id=env_config.skyswitch_tenant_id,
    )

    return FullConfig(
        env=env_config,
        default_rates=default_rates,
        clients=clients,
        vitelity=vitelity,
        skyswitch=skyswitch,
        fcc_safe_harbor=yaml_config.get("fcc_safe_harbor", {}),
        jurisdiction=yaml_config.get("jurisdiction", {}),
        reporting=yaml_config.get("reporting", {}),
    )
