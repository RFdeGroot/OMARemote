// The sign-in prompt's domain mapping (realm.hpp). Run by tests/test_session.py (PromptDomain);
// prints FAIL lines, exit 1.

#include "realm.hpp"

#include <cstdio>

static int failures = 0;

static void expect(const std::string& got, const std::string& want, const char* what)
{
	if (got != want)
	{
		printf("FAIL %s: got '%s', wanted '%s'\n", what, got.c_str(), want.c_str());
		failures++;
	}
}

static std::string domain_of(std::string user, std::string domain, const std::string& realm)
{
	oma::map_credentials(user, domain, realm);
	return domain;
}

static std::string user_of(std::string user, std::string domain, const std::string& realm)
{
	oma::map_credentials(user, domain, realm);
	return user;
}

int main()
{
	expect(oma::map_domain("ACME", "ACME.LAN"), "acme.lan", "netbios name");
	expect(oma::map_domain("acme", "ACME.LAN"), "acme.lan", "lower case");
	expect(oma::map_domain("corp", "ACME.LAN"), "corp", "other domain");
	expect(oma::map_domain("acme.lan", "ACME.LAN"), "acme.lan", "already dotted");
	expect(oma::map_domain("ACME", ""), "ACME", "no realm");
	expect(oma::map_domain("DEV", "ACME.LAN DEV.LAN"), "dev.lan", "second candidate");
	expect(oma::map_domain("ACME", "ACME.LAN ACME.EXAMPLE"), "acme.lan", "first match wins");
	expect(oma::map_domain("ACME", "BAD;X ACME.LAN"), "acme.lan", "bad candidate skipped");
	expect(oma::map_domain("ACME", "ACME"), "ACME", "dotless realm");
	expect(oma::map_domain("ACME", "ACME.LAN;x"), "ACME", "bad realm");
	expect(oma::map_domain("ACME", ".ACME.LAN"), "ACME", "bad realm start");
	expect(oma::map_domain("", "ACME.LAN"), "", "empty");

	expect(domain_of("me", "ACME", "ACME.LAN"), "acme.lan", "typed domain");
	expect(domain_of("ACME\\me", "", "ACME.LAN"), "acme.lan", "down-level name: domain");
	expect(user_of("ACME\\me", "", "ACME.LAN"), "me", "down-level name: user");
	expect(domain_of("corp\\me", "", "ACME.LAN"), "", "other down-level domain");
	expect(user_of("corp\\me", "", "ACME.LAN"), "corp\\me", "other down-level user");
	expect(user_of("ACME\\me", "x", "ACME.LAN"), "ACME\\me", "domain typed too");
	expect(user_of("me@ACME", "", "ACME.LAN"), "me@acme.lan", "upn");
	expect(user_of("me@corp.lan", "", "ACME.LAN"), "me@corp.lan", "upn other");
	expect(user_of("me", "", "ACME.LAN"), "me", "plain user");
	expect(domain_of("me", "ACME ", "ACME.LAN"), "acme.lan", "trailing space");
	expect(user_of("me@ACME ", "", "ACME.LAN"), "me@acme.lan", "upn, trailing space");
	expect(domain_of(" ACME\\me", "", "ACME.LAN"), "acme.lan", "down-level name, leading space");
	expect(user_of("ACME\\me@ACME", "", "ACME.LAN"), "ACME\\me@acme.lan", "down-level and upn: not split");
	expect(domain_of("ACME\\me@ACME", "", "ACME.LAN"), "", "down-level and upn: no domain");

	if (!failures)
		printf("ok\n");
	return failures ? 1 : 0;
}
