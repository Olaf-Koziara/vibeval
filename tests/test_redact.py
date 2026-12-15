"""Testy redakcji sekretów i kluczy Cognitum/OmniRoute."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mac"))
import redact


class TestCognitumKeys:
    """Testy redakcji kluczy Cognitum (cog_ prefix, hex only)."""

    def test_cognitum_key_lowercase_hex_redacted(self):
        """Klucz Cognitum z małymi literami hex jest redagowany."""
        text = "cog_abcdefabcdefabcdefab"
        result = redact.redact_text(text)
        assert result == "[REDACTED]"

    def test_cognitum_key_mixed_hex_redacted(self):
        """Klucz Cognitum z cyframi i małymi literami hex jest redagowany."""
        text = "cog_1234567890abcdef1234"
        result = redact.redact_text(text)
        assert result == "[REDACTED]"

    def test_cognitum_key_long_hex_redacted(self):
        """Długi klucz Cognitum jest redagowany."""
        text = "cog_abcdefabcdefabcdefab1234567890abcdef"
        result = redact.redact_text(text)
        assert result == "[REDACTED]"

    def test_cognitum_key_uppercase_hex_not_redacted(self):
        """Klucz Cognitum z wielkimi literami NIE jest redagowany (tylko lowercase hex)."""
        text = "cog_ABCDEFABCDEFABCDEFAB"
        result = redact.redact_text(text)
        assert result == text  # unchanged

    def test_cognitum_key_non_hex_not_redacted(self):
        """Klucz Cognitum z literami spoza hex (g-z) NIE jest redagowany."""
        text = "cog_ghijklmnopqrstuvwxyz"
        result = redact.redact_text(text)
        assert result == text  # unchanged

    def test_cognitum_key_partial_hex_not_redacted(self):
        """Klucz zawierający znaki nie-hex (np. g) NIE jest redagowany."""
        text = "cog_abcdefghijklmnopqrst"  # contains g-t
        result = redact.redact_text(text)
        assert result == text  # unchanged

    def test_cognitum_key_too_short_not_redacted(self):
        """Za krótki klucz Cognitum (<20 hex chars) NIE jest redagowany."""
        text = "cog_abcdefabcdefabcd"  # only 18 hex chars
        result = redact.redact_text(text)
        assert result == text  # unchanged

    def test_cognitum_key_in_context_redacted(self):
        """Klucz Cognitum w kontekście tekstu jest redagowany."""
        text = "My API key is cog_abcdef1234567890abcd for the service"
        result = redact.redact_text(text)
        assert result == "My API key is [REDACTED] for the service"

    def test_cognitum_key_multiple_in_text_all_redacted(self):
        """Wiele kluczy Cognitum w tekście - wszystkie redagowane."""
        text = "key1: cog_abcdefabcdefabcdefab key2: cog_1234567890abcdef1234"
        result = redact.redact_text(text)
        assert result == "key1: [REDACTED] key2: [REDACTED]"


class TestOmniRouteKeys:
    """Testy redakcji kluczy OmniRoute (omni_ prefix, alphanumeric + _ -)."""

    def test_omniroute_key_alphanumeric_redacted(self):
        """Klucz OmniRoute alfanumeryczny jest redagowany."""
        text = "omni_abcdefghijklmnopqrstuvwxyz123456"
        result = redact.redact_text(text)
        assert result == "[REDACTED]"

    def test_omniroute_key_with_underscore_dash_redacted(self):
        """Klucz OmniRoute z podkreślnikami i myślnikami jest redagowany (min 20 chars)."""
        text = "omni_abc-def_ghi-jkl-mno-pqr"  # 25 chars after omni_
        result = redact.redact_text(text)
        assert result == "[REDACTED]"

    def test_omniroute_key_min_length_redacted(self):
        """Klucz OmniRoute o min. długości (20 chars po prefixie) jest redagowany."""
        text = "omni_abcdefghijklmnopqrst"  # 20 chars
        result = redact.redact_text(text)
        assert result == "[REDACTED]"

    def test_omniroute_key_in_context_redacted(self):
        """Klucz OmniRoute w kontekście jest redagowany."""
        text = "OMNIROUTE_API_KEY=omni_abcdefghijklmnopqrst"
        result = redact.redact_text(text)
        assert result == "OMNIROUTE_API_KEY=[REDACTED]"


class TestExistingPatterns:
    """Testy istniejących wzorców redakcji (regresja)."""

    def test_openai_key_redacted(self):
        """Klucz OpenAI (sk-...) jest redagowany."""
        text = "sk-" + "a" * 24
        result = redact.redact_text(text)
        assert result == "[REDACTED]"

    def test_github_token_redacted(self):
        """Token GitHub (ghp_...) jest redagowany."""
        text = "ghp_abcdefghijklmnopqrstuvwx"  # 24 chars after ghp_
        result = redact.redact_text(text)
        assert result == "[REDACTED]"

    def test_slack_token_redacted(self):
        """Token Slack (xoxb-/xoxp-/xoxa-) jest redagowany."""
        for prefix in ["xoxb-", "xoxp-", "xoxa-"]:
            text = f"{prefix}abcdefghijklmnopqrstuvwxyz"
            result = redact.redact_text(text)
            assert result == "[REDACTED]", f"Failed for {prefix}"

    def test_aws_access_key_redacted(self):
        """AWS Access Key (AKIA...) jest redagowany."""
        text = "AKIA" + "A" * 16
        result = redact.redact_text(text)
        assert result == "[REDACTED]"

    def test_bearer_token_redacted(self):
        """Bearer token jest redagowany."""
        text = "Bearer abcdefghijklmnopqrstuvwxyz"
        result = redact.redact_text(text)
        assert result == "Bearer [REDACTED]"

    def test_private_key_redacted(self):
        """Prywatny klucz PEM jest redagowany."""
        text = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEabc123\n-----END " + "RSA PRIVATE KEY-----"
        result = redact.redact_text(text)
        assert result == "[REDACTED KEY]"

    def test_query_param_token_redacted(self):
        """Token w query param jest redagowany."""
        text = "https://example.com?token=secret123"
        result = redact.redact_text(text)
        assert result == "https://example.com?token=[REDACTED]"

    def test_query_param_key_redacted(self):
        """Key w query param jest redagowany."""
        text = "https://example.com?key=mykey123"
        result = redact.redact_text(text)
        assert result == "https://example.com?key=[REDACTED]"

    def test_query_param_secret_redacted(self):
        """Secret w query param jest redagowany."""
        text = "https://example.com?secret=mysecret"
        result = redact.redact_text(text)
        assert result == "https://example.com?secret=[REDACTED]"

    def test_query_param_password_redacted(self):
        """Password w query param jest redagowany."""
        text = "https://example.com?password=mypass"
        result = redact.redact_text(text)
        assert result == "https://example.com?password=[REDACTED]"

    def test_query_param_pwd_redacted(self):
        """pwd w query param jest redagowany."""
        text = "https://example.com?pwd=mypwd"
        result = redact.redact_text(text)
        assert result == "https://example.com?pwd=[REDACTED]"

    def test_jwt_redacted(self):
        """JWT token jest redagowany."""
        text = "eyJ" + "a" * 12 + "." + "eyJ" + "b" * 12 + "." + "c" * 12
        result = redact.redact_text(text)
        assert result == "[REDACTED JWT]"

    def test_password_plaintext_redacted(self):
        """Hasło w jawnym tekście jest redagowane."""
        text = "password = secret123"
        result = redact.redact_text(text)
        assert result == "password: [REDACTED]"

    def test_polish_haslo_redacted(self):
        """Polskie 'hasło' jest redagowane."""
        text = "hasło: moje_tajne_haslo"
        result = redact.redact_text(text)
        assert result == "hasło: [REDACTED]"


class TestBankDomains:
    """Testy skracania URL bankowych do hostname."""

    def test_mbank_url_shortened(self):
        """URL mBank skracany do hostname."""
        url = "https://mbank.pl/login"
        result = redact.redact_url(url)
        assert result == "mbank.pl"

    def test_ipko_url_shortened(self):
        """URL iPKO skracany do hostname."""
        url = "https://www.ipko.pl/account?token=secret"
        result = redact.redact_url(url)
        assert result == "ipko.pl"

    def test_non_bank_url_kept_with_redacted_params(self):
        """URL niebankowy zachowany, parametry redagowane."""
        url = "https://example.com/page?key=abc123&token=xyz"
        result = redact.redact_url(url)
        assert result == "https://example.com/page?key=[REDACTED]&token=[REDACTED]"

    def test_bank_url_with_secret_params_shortened(self):
        """URL bankowy z parametrami - skracany do hostname (parametry pomijane)."""
        url = "https://pkobp.pl/transfer?amount=100&token=secret"
        result = redact.redact_url(url)
        assert result == "pkobp.pl"


class TestIgnoredWindows:
    """Testy wykrywania okien do pominięcia."""

    def test_keepassxc_ignored(self):
        """KeePassXC okno jest ignorowane."""
        assert redact.should_ignore_window("KeePassXC - Database", "KeePassXC") is True

    def test_1password_ignored(self):
        """1Password okno jest ignorowane."""
        assert redact.should_ignore_window("1Password", "1Password") is True

    def test_incognito_window_ignored(self):
        """Okno incognito jest ignorowane."""
        assert redact.should_ignore_window("Incognito - Chrome", "Chrome") is True

    def test_private_browsing_ignored(self):
        """Tryb prywatny jest ignorowane."""
        assert redact.should_ignore_window("Private Browsing - Firefox", "Firefox") is True

    def test_normal_window_not_ignored(self):
        """Normalne okno NIE jest ignorowane."""
        assert redact.should_ignore_window("Visual Studio Code", "Code") is False

    def test_incognito_url_detected(self):
        """URL incognito wykrywany."""
        assert redact.is_incognito_url("chrome-extension://abcdefghijklmnopqrstuvwxyz/") is True
        assert redact.is_incognito_url("https://example.com") is False


class TestEdgeCases:
    """Testy przypadków brzegowych."""

    def test_none_input_returns_none(self):
        """None na wejściu zwraca None."""
        assert redact.redact_text(None) is None
        assert redact.redact_url(None) is None

    def test_empty_string_returns_empty(self):
        """Pusty string zwraca pusty string."""
        assert redact.redact_text("") == ""
        assert redact.redact_url("") == ""

    def test_no_secrets_unchanged(self):
        """Tekst bez sekretów pozostaje bez zmian."""
        text = "To jest zwykły tekst bez żadnych sekretów."
        result = redact.redact_text(text)
        assert result == text

    def test_redact_text_handles_newlines(self):
        """Tekst z nowymi liniami jest obsługiwany."""
        text = "line1\nline2\npassword = secret\nline4"
        result = redact.redact_text(text)
        assert "password: [REDACTED]" in result