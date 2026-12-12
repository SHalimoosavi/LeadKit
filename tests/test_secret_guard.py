from leadkit.secret_guard import find_secret_patterns


def test_detects_common_credential_formats_without_echoing_values():
    samples = [
        "AKIA" + "A" * 16,
        "ghp_" + "a" * 36,
        "github_pat_" + "a" * 55,
        "xoxb-" + ("12345" + "67890") + "-abcdef",
        "AIza" + "a" * 35,
        "sk_live_" + "a" * 30,
        "-----BEGIN " + "RSA PRIVATE KEY" + "-----",
    ]
    labels = [find_secret_patterns(sample) for sample in samples]
    assert labels == [
        ["aws-access-key"],
        ["github-token"],
        ["github-fine-grained-token"],
        ["slack-token"],
        ["google-api-key"],
        ["stripe-live-key"],
        ["private-key"],
    ]


def test_ordinary_placeholders_are_not_secrets():
    assert find_secret_patterns("GITHUB_TOKEN=your_token_here") == []
    assert find_secret_patterns("api_key=example-placeholder") == []
