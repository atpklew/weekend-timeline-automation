from weekend_timeline.config import infer_snow_environment, environment_label


def test_known_servicenow_hosts_are_labeled_correctly():
    assert infer_snow_environment("https://atpco.service-now.com") == "production"
    assert infer_snow_environment("https://atpcodev.service-now.com") == "development"
    assert environment_label("production") == "PROD"
    assert environment_label("development") == "DEV"


def test_explicit_environment_wins_for_custom_url():
    assert infer_snow_environment("https://custom.service-now.com", "production") == "production"
