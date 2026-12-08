#pragma once

// A domain typed in the sign-in prompt, the way bin/omaremote-session's kerberos_domain treats a
// saved one: "ACME" becomes "acme.lan" when the Kerberos realm is ACME.LAN, because Kerberos needs the
// DNS name as its realm (FreeRDP takes the realm from the domain) and otherwise falls back to NTLM.

#include <cctype>
#include <string>

namespace oma
{

// One realm from the session (OMAREMOTE_KRB_REALMS): plain host-name characters, at most 253.
inline bool valid_realm(const std::string& realm)
{
	if (realm.empty() || realm.size() > 253 || realm.front() == '.' || realm.front() == '-')
		return false;
	for (const unsigned char c : realm)
		if (!(isalnum(c) || c == '.' || c == '-' || c == '_'))
			return false;
	return true;
}

// "ACME" -> "acme.lan" for the first of the realms ("ACME.LAN DEV.LAN": the session's realm, then its
// DNS search domains, at most 8) whose first label is the typed name; anything else unchanged.
inline std::string map_domain(const std::string& domain, const std::string& realms)
{
	if (domain.empty() || domain.find('.') != std::string::npos)
		return domain;
	std::string typed = domain;
	for (auto& c : typed)
		c = static_cast<char>(toupper(static_cast<unsigned char>(c)));
	size_t pos = 0;
	for (int n = 0; n < 8 && pos < realms.size(); n++)
	{
		size_t end = realms.find(' ', pos);
		if (end == std::string::npos)
			end = realms.size();
		std::string realm = realms.substr(pos, end - pos);
		pos = end + 1;
		if (!valid_realm(realm))
			continue;
		const auto dot = realm.find('.');
		if (dot == std::string::npos || dot == 0)
			continue;
		std::string label = realm.substr(0, dot);
		for (auto& c : label)
			c = static_cast<char>(toupper(static_cast<unsigned char>(c)));
		if (label != typed)
			continue;
		for (auto& c : realm)
			c = static_cast<char>(tolower(static_cast<unsigned char>(c)));
		return realm;
	}
	return domain;
}

// The user field too: "ACME\user" with no domain typed splits into domain and user, "user@ACME"
// becomes "user@acme.lan". Leaves both alone when nothing matches the realm.
inline void map_credentials(std::string& user, std::string& domain, const std::string& realms)
{
	if (domain.empty())
	{
		const auto slash = user.find('\\');
		if (slash != std::string::npos && slash > 0 && slash + 1 < user.size() && user.find('\\', slash + 1) == std::string::npos)
		{
			const std::string mapped = map_domain(user.substr(0, slash), realms);
			if (mapped != user.substr(0, slash))
			{
				domain = mapped;
				user = user.substr(slash + 1);
			}
			return;
		}
	}
	const auto at = user.rfind('@');
	if (at != std::string::npos && at > 0 && at + 1 < user.size())
	{
		const std::string mapped = map_domain(user.substr(at + 1), realms);
		if (mapped != user.substr(at + 1))
			user = user.substr(0, at + 1) + mapped;
	}
	domain = map_domain(domain, realms);
}

} // namespace oma
