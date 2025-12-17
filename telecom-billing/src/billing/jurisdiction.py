"""
Jurisdiction Classification Engine

This module determines whether a call is:
- Interstate (between states) - typically lower rates
- Intrastate (within same state) - typically higher rates
- International
- Toll-free

This is THE CRITICAL COMPONENT that drives billing calculations.
The ratio of interstate to intrastate minutes determines charges.

Per FCC regulations, proper jurisdiction classification is required for:
- USF (Universal Service Fund) contributions
- Regulatory compliance
- Accurate billing

Reference: 47 CFR §64.1601
"""

from dataclasses import dataclass
from typing import Optional
import re


@dataclass
class JurisdictionResult:
    """Result of jurisdiction classification."""

    jurisdiction: str  # 'interstate', 'intrastate', 'international', 'toll_free', 'local'
    source_state: Optional[str]
    destination_state: Optional[str]
    confidence: float  # 0.0 to 1.0
    reason: str


class JurisdictionClassifier:
    """
    Classifies calls by jurisdiction using NPA-NXX (area code) lookup.

    This is based on the NANPA (North American Numbering Plan Administrator)
    database which maps area codes to states/provinces.
    """

    # NPA (Area Code) to State mapping
    # This is a comprehensive mapping of US area codes
    NPA_TO_STATE = {
        # Alabama
        "205": "AL", "251": "AL", "256": "AL", "334": "AL", "938": "AL",
        # Alaska
        "907": "AK",
        # Arizona
        "480": "AZ", "520": "AZ", "602": "AZ", "623": "AZ", "928": "AZ",
        # Arkansas
        "479": "AR", "501": "AR", "870": "AR",
        # California
        "209": "CA", "213": "CA", "310": "CA", "323": "CA", "341": "CA",
        "408": "CA", "415": "CA", "424": "CA", "442": "CA", "510": "CA",
        "530": "CA", "559": "CA", "562": "CA", "619": "CA", "626": "CA",
        "628": "CA", "650": "CA", "657": "CA", "661": "CA", "669": "CA",
        "707": "CA", "714": "CA", "747": "CA", "760": "CA", "805": "CA",
        "818": "CA", "820": "CA", "831": "CA", "840": "CA", "858": "CA",
        "909": "CA", "916": "CA", "925": "CA", "949": "CA", "951": "CA",
        # Colorado
        "303": "CO", "719": "CO", "720": "CO", "970": "CO", "983": "CO",
        # Connecticut
        "203": "CT", "475": "CT", "860": "CT", "959": "CT",
        # Delaware
        "302": "DE",
        # Florida
        "239": "FL", "305": "FL", "321": "FL", "352": "FL", "386": "FL",
        "407": "FL", "561": "FL", "727": "FL", "754": "FL", "772": "FL",
        "786": "FL", "813": "FL", "850": "FL", "863": "FL", "904": "FL",
        "941": "FL", "954": "FL",
        # Georgia
        "229": "GA", "404": "GA", "470": "GA", "478": "GA", "678": "GA",
        "706": "GA", "762": "GA", "770": "GA", "912": "GA", "943": "GA",
        # Hawaii
        "808": "HI",
        # Idaho
        "208": "ID", "986": "ID",
        # Illinois
        "217": "IL", "224": "IL", "309": "IL", "312": "IL", "331": "IL",
        "618": "IL", "630": "IL", "708": "IL", "773": "IL", "779": "IL",
        "815": "IL", "847": "IL", "872": "IL",
        # Indiana
        "219": "IN", "260": "IN", "317": "IN", "463": "IN", "574": "IN",
        "765": "IN", "812": "IN", "930": "IN",
        # Iowa
        "319": "IA", "515": "IA", "563": "IA", "641": "IA", "712": "IA",
        # Kansas
        "316": "KS", "620": "KS", "785": "KS", "913": "KS",
        # Kentucky
        "270": "KY", "364": "KY", "502": "KY", "606": "KY", "859": "KY",
        # Louisiana
        "225": "LA", "318": "LA", "337": "LA", "504": "LA", "985": "LA",
        # Maine
        "207": "ME",
        # Maryland
        "240": "MD", "301": "MD", "410": "MD", "443": "MD", "667": "MD",
        # Massachusetts
        "339": "MA", "351": "MA", "413": "MA", "508": "MA", "617": "MA",
        "774": "MA", "781": "MA", "857": "MA", "978": "MA",
        # Michigan
        "231": "MI", "248": "MI", "269": "MI", "313": "MI", "517": "MI",
        "586": "MI", "616": "MI", "734": "MI", "810": "MI", "906": "MI",
        "947": "MI", "989": "MI",
        # Minnesota
        "218": "MN", "320": "MN", "507": "MN", "612": "MN", "651": "MN",
        "763": "MN", "952": "MN",
        # Mississippi
        "228": "MS", "601": "MS", "662": "MS", "769": "MS",
        # Missouri
        "314": "MO", "417": "MO", "573": "MO", "636": "MO", "660": "MO",
        "816": "MO", "975": "MO",
        # Montana
        "406": "MT",
        # Nebraska
        "308": "NE", "402": "NE", "531": "NE",
        # Nevada
        "702": "NV", "725": "NV", "775": "NV",
        # New Hampshire
        "603": "NH",
        # New Jersey
        "201": "NJ", "551": "NJ", "609": "NJ", "640": "NJ", "732": "NJ",
        "848": "NJ", "856": "NJ", "862": "NJ", "908": "NJ", "973": "NJ",
        # New Mexico
        "505": "NM", "575": "NM",
        # New York
        "212": "NY", "315": "NY", "332": "NY", "347": "NY", "516": "NY",
        "518": "NY", "585": "NY", "607": "NY", "631": "NY", "646": "NY",
        "680": "NY", "716": "NY", "718": "NY", "838": "NY", "845": "NY",
        "914": "NY", "917": "NY", "929": "NY", "934": "NY",
        # North Carolina
        "252": "NC", "336": "NC", "704": "NC", "743": "NC", "828": "NC",
        "910": "NC", "919": "NC", "980": "NC", "984": "NC",
        # North Dakota
        "701": "ND",
        # Ohio
        "216": "OH", "220": "OH", "234": "OH", "283": "OH", "330": "OH",
        "380": "OH", "419": "OH", "440": "OH", "513": "OH", "567": "OH",
        "614": "OH", "740": "OH", "937": "OH",
        # Oklahoma
        "405": "OK", "539": "OK", "580": "OK", "918": "OK",
        # Oregon
        "458": "OR", "503": "OR", "541": "OR", "971": "OR",
        # Pennsylvania
        "215": "PA", "223": "PA", "267": "PA", "272": "PA", "412": "PA",
        "445": "PA", "484": "PA", "570": "PA", "582": "PA", "610": "PA",
        "717": "PA", "724": "PA", "814": "PA", "835": "PA", "878": "PA",
        # Rhode Island
        "401": "RI",
        # South Carolina
        "803": "SC", "839": "SC", "843": "SC", "854": "SC", "864": "SC",
        # South Dakota
        "605": "SD",
        # Tennessee
        "423": "TN", "615": "TN", "629": "TN", "731": "TN", "865": "TN",
        "901": "TN", "931": "TN",
        # Texas
        "210": "TX", "214": "TX", "254": "TX", "281": "TX", "325": "TX",
        "346": "TX", "361": "TX", "409": "TX", "430": "TX", "432": "TX",
        "469": "TX", "512": "TX", "682": "TX", "713": "TX", "726": "TX",
        "737": "TX", "806": "TX", "817": "TX", "830": "TX", "832": "TX",
        "903": "TX", "915": "TX", "936": "TX", "940": "TX", "956": "TX",
        "972": "TX", "979": "TX",
        # Utah
        "385": "UT", "435": "UT", "801": "UT",
        # Vermont
        "802": "VT",
        # Virginia
        "276": "VA", "434": "VA", "540": "VA", "571": "VA", "703": "VA",
        "757": "VA", "804": "VA", "826": "VA", "948": "VA",
        # Washington
        "206": "WA", "253": "WA", "360": "WA", "425": "WA", "509": "WA",
        "564": "WA",
        # Washington DC
        "202": "DC",
        # West Virginia
        "304": "WV", "681": "WV",
        # Wisconsin
        "262": "WI", "274": "WI", "414": "WI", "534": "WI", "608": "WI",
        "715": "WI", "920": "WI",
        # Wyoming
        "307": "WY",
        # US Territories
        "340": "VI",  # US Virgin Islands
        "671": "GU",  # Guam
        "684": "AS",  # American Samoa
        "787": "PR", "939": "PR",  # Puerto Rico
        "670": "MP",  # Northern Mariana Islands
    }

    # Toll-free prefixes
    TOLL_FREE_NPAS = {"800", "833", "844", "855", "866", "877", "888"}

    # International prefix
    INTERNATIONAL_PREFIX = "011"

    def __init__(self, indeterminate_handling: str = "intrastate"):
        """
        Initialize classifier.

        Args:
            indeterminate_handling: How to handle calls where jurisdiction
                                   cannot be determined. Options:
                                   - 'intrastate': Bill at higher rate (conservative)
                                   - 'interstate': Bill at lower rate
                                   - 'safe_harbor': Use FCC 64.9% ratio
        """
        self.indeterminate_handling = indeterminate_handling

    def classify(
        self,
        source_number: str,
        destination_number: str,
        source_state_override: Optional[str] = None,
        destination_state_override: Optional[str] = None,
    ) -> JurisdictionResult:
        """
        Classify a call's jurisdiction.

        Args:
            source_number: Calling number (ANI)
            destination_number: Called number (DNIS)
            source_state_override: Override source state lookup
            destination_state_override: Override destination state lookup

        Returns:
            JurisdictionResult with classification details
        """
        # Normalize numbers
        src = self._normalize_number(source_number)
        dst = self._normalize_number(destination_number)

        # Check for international
        if dst.startswith(self.INTERNATIONAL_PREFIX) or (
            len(dst) > 11 and not dst.startswith("1")
        ):
            return JurisdictionResult(
                jurisdiction="international",
                source_state=None,
                destination_state=None,
                confidence=1.0,
                reason="International destination",
            )

        # Check for toll-free destination
        dst_npa = self._extract_npa(dst)
        if dst_npa in self.TOLL_FREE_NPAS:
            return JurisdictionResult(
                jurisdiction="toll_free",
                source_state=None,
                destination_state=None,
                confidence=1.0,
                reason=f"Toll-free destination ({dst_npa})",
            )

        # Determine states
        src_state = source_state_override or self._get_state(src)
        dst_state = destination_state_override or self._get_state(dst)

        # If we can't determine either state
        if not src_state or not dst_state:
            return JurisdictionResult(
                jurisdiction=self.indeterminate_handling,
                source_state=src_state,
                destination_state=dst_state,
                confidence=0.5,
                reason=f"Indeterminate - defaulting to {self.indeterminate_handling}",
            )

        # Compare states
        if src_state == dst_state:
            return JurisdictionResult(
                jurisdiction="intrastate",
                source_state=src_state,
                destination_state=dst_state,
                confidence=1.0,
                reason=f"Same state: {src_state}",
            )
        else:
            return JurisdictionResult(
                jurisdiction="interstate",
                source_state=src_state,
                destination_state=dst_state,
                confidence=1.0,
                reason=f"Different states: {src_state} -> {dst_state}",
            )

    def _normalize_number(self, number: str) -> str:
        """Normalize phone number to digits only."""
        if not number:
            return ""
        return "".join(c for c in number if c.isdigit())

    def _extract_npa(self, number: str) -> str:
        """Extract NPA (area code) from number."""
        digits = self._normalize_number(number)

        if len(digits) == 11 and digits.startswith("1"):
            return digits[1:4]
        elif len(digits) == 10:
            return digits[0:3]
        elif len(digits) >= 3:
            return digits[0:3]
        return ""

    def _get_state(self, number: str) -> Optional[str]:
        """Look up state from NPA."""
        npa = self._extract_npa(number)
        return self.NPA_TO_STATE.get(npa)

    def classify_batch(
        self, records: list[tuple[str, str]]
    ) -> list[JurisdictionResult]:
        """
        Classify multiple calls efficiently.

        Args:
            records: List of (source_number, destination_number) tuples

        Returns:
            List of JurisdictionResult objects
        """
        return [self.classify(src, dst) for src, dst in records]

    def get_ratio_for_indeterminate(
        self, use_safe_harbor: bool = True
    ) -> tuple[float, float]:
        """
        Get interstate/intrastate ratio for indeterminate calls.

        Per FCC safe harbor (64.9% interstate / 35.1% intrastate),
        or use custom ratio.

        Returns:
            Tuple of (interstate_ratio, intrastate_ratio)
        """
        if use_safe_harbor:
            return (0.649, 0.351)
        else:
            # Default to 50/50 if not using safe harbor
            return (0.5, 0.5)
