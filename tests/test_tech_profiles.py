import pytest

from zavisha_core.tech_profiles import SECRET_PATTERNS, is_secret_path


def test_pattern_list_is_the_agreed_one():
    assert SECRET_PATTERNS == (".env", ".env.*", "app/etc/env.php", "auth.json", "*.pem", "*.key", "*.p12",
                               "*.pfx", "id_rsa*", "secrets.*", "credentials*", "*.tfstate")


@pytest.mark.parametrize("rel", [
    ".env", ".env.local", "app/etc/env.php", "shop/app/etc/env.php", "auth.json", "a/b/server.pem",
    "k.key", "x.p12", "x.pfx", "id_rsa", "id_rsa.pub", "secrets.yml", "credentials.json", "infra/prod.tfstate",
    "APP\\ETC\\ENV.PHP", "Dir\\.ENV", "config/Credentials.xml", "credentials/readme.txt",
])
def test_secret_paths(rel):
    assert is_secret_path(rel)


@pytest.mark.parametrize("rel", ["", "app/etc/config.php", "src/env.php", "README.md", "src/environment.ts",
                                 "docs/auth.md", "app/code/Foo/Model.php", "keys.md"])
def test_non_secret_paths(rel):
    assert not is_secret_path(rel)
