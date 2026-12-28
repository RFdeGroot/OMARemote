// gliff-proto-test: checks native/gliff/msg.hpp against the bytes gliff-proto's own test
// (encodings_are_stable in crates/gliff-proto/src/msg.rs) says are the protocol. Prints one line
// per failure and exits 1; tests/test_gliff.py runs it.

#include "../common/link.hpp"
#include "askpass.hpp"
#include "clipboard.hpp"
#include "msg.hpp"
#include "seat.hpp"
#include "video.hpp"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <fcntl.h>
#include <filesystem>
#include <poll.h>
#include <sys/stat.h>
#include <unistd.h>
#include <cstring>
#include <string>
#include <vector>

static int failures = 0;

static std::string hex(const std::string& s)
{
	static const char* digits = "0123456789abcdef";
	std::string out;
	for (unsigned char c : s)
	{
		out += digits[c >> 4];
		out += digits[c & 15];
	}
	return out;
}

static std::string unhex(const std::string& h)
{
	std::string out;
	for (size_t i = 0; i + 1 < h.size(); i += 2)
		out += char(std::stoi(h.substr(i, 2), nullptr, 16));
	return out;
}

static void expect(bool ok, const char* what)
{
	if (!ok)
	{
		printf("FAIL %s\n", what);
		failures++;
	}
}

static void encodes(const std::string& got, const char* want, const char* what)
{
	if (hex(got) != want)
	{
		printf("FAIL %s: %s, want %s\n", what, hex(got).c_str(), want);
		failures++;
	}
}

// gliff-proto's split_yuv444 (chroma.rs), into planar main and aux pictures, and NV12 copies.
struct Picture
{
	int w, h;
	std::vector<uint8_t> y, u, v, uv; // u, v: planar (w/2 x h/2); uv: the same, interleaved
	gliff::Planes planar() const { return { y.data(), w, u.data(), v.data(), w / 2, 1 }; }
	gliff::Planes nv12() const { return { y.data(), w, uv.data(), uv.data() + 1, w, 2 }; }
};

static void split(int w, int h, const std::vector<uint8_t>& Y, const std::vector<uint8_t>& U,
                  const std::vector<uint8_t>& V, Picture& main, Picture& aux)
{
	for (Picture* p : { &main, &aux })
	{
		p->w = w;
		p->h = h;
		p->y.assign(size_t(w * h), 0);
		p->u.assign(size_t(w * h / 4), 0);
		p->v.assign(size_t(w * h / 4), 0);
		p->uv.assign(size_t(w * h / 2), 0);
	}
	main.y = Y;
	for (int by = 0; by < h / 2; by++)
		for (int bx = 0; bx < w / 2; bx++)
		{
			const int c = by * (w / 2) + bx;
			main.u[c] = U[2 * by * w + 2 * bx];
			main.v[c] = V[2 * by * w + 2 * bx];
			aux.u[c] = U[2 * by * w + 2 * bx + 1];
			aux.v[c] = V[2 * by * w + 2 * bx + 1];
		}
	for (int y = 0; y < h / 2; y++)
		for (int x = 0; x < w; x++)
		{
			aux.y[y * w + x] = U[(2 * y + 1) * w + x];
			aux.y[(h / 2 + y) * w + x] = V[(2 * y + 1) * w + x];
		}
	for (Picture* p : { &main, &aux })
		for (int i = 0; i < w * h / 4; i++)
		{
			p->uv[2 * i] = p->u[i];
			p->uv[2 * i + 1] = p->v[i];
		}
}

// Copied files are read from the descriptors taken when they were offered: whatever is swapped into
// the path afterwards (a folder for a symlink, the file for a FIFO or another file, the root itself)
// never hands the remote anything but the file that was offered.
static std::string write_file(const std::filesystem::path& p, const std::string& text)
{
	FILE* f = fopen(p.c_str(), "w");
	if (f)
	{
		fputs(text.c_str(), f);
		fclose(f);
	}
	return text;
}

static std::string read_fd(int fd)
{
	std::string s;
	char buf[256];
	for (ssize_t n; fd >= 0 && (n = read(fd, buf, sizeof buf)) > 0;)
		s.append(buf, size_t(n));
	if (fd >= 0)
		close(fd);
	return s;
}

static void offered_file_tests()
{
	namespace fs = std::filesystem;
	char tmpl[] = "/tmp/gliff-proto-test-XXXXXX";
	if (!mkdtemp(tmpl))
		return expect(false, "a scratch folder");
	const fs::path dir(tmpl);
	fs::create_directories(dir / "copied" / "sub");
	fs::create_directories(dir / "private");
	write_file(dir / "copied" / "sub" / "a", "offered a");
	write_file(dir / "copied" / "sub" / "b", "offered b");
	write_file(dir / "copied" / "sub" / "c", "offered c");
	write_file(dir / "copied" / "top", "offered top");
	write_file(dir / "private" / "a", "private");
	write_file(dir / "single", "offered single");
	fs::create_symlink(dir / "private" / "a", dir / "copied" / "link");
	fs::create_symlink(dir / "copied", dir / "rootlink");

	std::vector<gliff::ClipboardFile> entries;
	std::vector<gliff::OfferedFile> files;
	std::vector<int> roots;
	const bool listed = gliff::list_files({ (dir / "rootlink").string(), (dir / "single").string() }, entries, files, roots);
	expect(listed && roots.size() == 2, "copied roots listed and opened, a root that is a symlink followed");
	auto open = [&](const std::string& path) {
		for (size_t i = 0; i < entries.size(); i++)
			if (entries[i].path == path)
				return gliff::open_offered(roots[size_t(files[i].root)], files[i]);
		return -2;
	};
	expect(open("rootlink/link") == -2, "a symlink inside a copied folder is not offered");
	expect(read_fd(open("rootlink/sub/a")) == "offered a", "an offered file is read");

	// The folder in the middle of the path swapped for a symlink to a private folder.
	fs::rename(dir / "copied" / "sub", dir / "sub.old");
	fs::create_symlink(dir / "private", dir / "copied" / "sub");
	expect(open("rootlink/sub/a") == -1, "a folder in the path swapped for a symlink is not followed");
	fs::remove(dir / "copied" / "sub");
	fs::rename(dir / "sub.old", dir / "copied" / "sub");

	// The file swapped for a FIFO, and for another file.
	fs::remove(dir / "copied" / "sub" / "b");
	expect(mkfifo((dir / "copied" / "sub" / "b").c_str(), 0600) == 0, "a FIFO made");
	expect(open("rootlink/sub/b") == -1, "a file swapped for a FIFO is not opened");
	write_file(dir / "other", "not offered");
	fs::rename(dir / "other", dir / "copied" / "sub" / "c");
	expect(open("rootlink/sub/c") == -1, "a file swapped for another file is not opened");

	// The root itself swapped (its symlink pointed elsewhere, the folder moved away): the offered
	// files are still the ones read; a root file is read through its own descriptor.
	fs::remove(dir / "rootlink");
	fs::create_symlink(dir / "private", dir / "rootlink");
	expect(read_fd(open("rootlink/top")) == "offered top", "a root swapped after the offer is not reopened by name");
	fs::rename(dir / "single", dir / "single.old");
	write_file(dir / "single", "not offered");
	expect(read_fd(open("single")) == "offered single", "a root file is read through its descriptor");

	for (int fd : roots)
		close(fd);

	// A tree past the path cap is refused while it is walked, not after all of it.
	fs::create_directories(dir / "wide");
	for (int i = 0; i < 2300; i++)
		write_file(dir / "wide" / (std::to_string(i) + std::string(240, 'w')), "");
	entries.clear();
	files.clear();
	roots.clear();
	expect(!gliff::list_files({ (dir / "wide").string() }, entries, files, roots) && entries.size() < 2300,
	       "a tree past the path cap is refused while it is walked");
	for (int fd : roots)
		close(fd);
	fs::remove_all(dir);
}

namespace gliff
{
// Clipboard itself, with no compositor: nothing here touches the seat's selection (not focused
// when an offer comes; an empty selection when a read is cancelled).
struct ClipboardTest
{
	static ClipOffer offer(uint32_t serial)
	{
		ClipOffer o;
		o.serial = serial;
		o.mimes = { "text/plain" };
		return o;
	}

	static void run()
	{
		Seat seat;
		const auto send = [](const std::string&, const std::string&) {};
		const auto ui = [](const std::string&) {};
		{
			// Nothing moves at connect, ours on offer or not.
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.onOffer(offer(1));
			expect(!c.m_haveRemote, "the remote's clipboard at connect is not taken");
			c.onOffer(offer(2));
			expect(c.m_haveRemote && c.m_remote.serial == 2, "the next offer is taken");
		}
		{
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.setFocused(true);
			expect(c.m_localSerial == 0 && !c.m_localOffered, "focus at connect offers nothing");
			c.onOffer(offer(1));
			c.setFocused(false);
			c.setFocused(true);
			expect(c.m_localSerial == 0 && !c.m_remoteApplied, "focus coming back still moves nothing");
			c.localChanged(); // focused
			expect(c.m_localSerial == 1, "a copy during the session is offered");
		}
		{
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.localChanged(); // not focused
			expect(c.m_localSerial == 0, "a copy while not focused is not offered yet");
			c.setFocused(true);
			expect(c.m_localSerial == 1, "a copy during the session is offered on focus");
		}
		{
			// A reconnect: what was shared with this remote is offered again.
			Clipboard old(seat, send, ui);
			old.m_enabled = true;
			old.localChanged();
			Clipboard c(seat, send, ui, old.handover());
			c.m_enabled = true;
			c.setFocused(true);
			expect(c.m_localSerial == 1, "a reconnect offers a clipboard already shared");
		}
		{
			// A reconnect with the remote's copy waiting for focus: it is taken, not lost.
			Clipboard old(seat, send, ui);
			old.m_enabled = true;
			old.m_serverOffered = true;
			old.onOffer(offer(2));
			Clipboard c(seat, send, ui, old.handover());
			c.m_enabled = true;
			c.onOffer(offer(1));
			expect(c.m_haveRemote, "a reconnect takes back the remote's copy that waited for focus");
		}
		{
			// A password manager's selection is offered with its marker, and clearing it ends that.
			const std::vector<std::string> password = { "text/plain", "x-kde-passwordManagerHint" };
			{
				Clipboard off(seat, send, ui);
				off.m_enabled = true;
				off.m_focused = true;
				seat.m_selMimes = password;
				off.localChanged();
				expect(!off.m_localOffered && off.m_offeredMimes.empty(), "by default a password is not offered");
				seat.m_selMimes.clear();
			}
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.m_focused = true;
			c.setSharePasswords(true);
			seat.m_selMimes = password;
			c.localChanged();
			const auto& mimes = c.m_offeredMimes;
			expect(c.m_localOffered && std::find(mimes.begin(), mimes.end(), "x-kde-passwordManagerHint") != mimes.end(),
			       "a password is offered with its marker");
			seat.m_selMimes.clear();
			c.localChanged();
			expect(!c.m_localOffered && c.m_offeredMimes.empty() && c.m_localSerial == 2, "clearing it ends the offer");
			// Not looking: replaced or cleared, the offer ends at once.
			seat.m_selMimes = password;
			c.localChanged();
			c.setFocused(false);
			seat.m_selMimes.clear();
			c.localChanged();
			expect(!c.m_localOffered && c.m_localSerial == 4, "cleared while not focused: withdrawn at once");
			// At connect a password moves no more than anything else.
			seat.m_selMimes = password;
			Clipboard fresh(seat, send, ui);
			fresh.m_enabled = true;
			fresh.setSharePasswords(true);
			fresh.setFocused(true);
			expect(fresh.m_localSerial == 0, "a password on the clipboard at connect is not offered");
			seat.m_selMimes.clear();
		}
		{
			// A retry that fails before any offer keeps it, for the next retry.
			Clipboard old(seat, send, ui);
			old.m_enabled = true;
			old.m_serverOffered = true;
			old.onOffer(offer(2));
			Clipboard failed(seat, send, ui, old.handover());
			Clipboard c(seat, send, ui, failed.handover());
			c.m_enabled = true;
			c.onOffer(offer(1));
			expect(c.m_haveRemote, "a failed retry does not forget the remote's copy that waited");
		}
		{
			// A copy here during the retries is newer: the old remote copy is not taken over it.
			Clipboard old(seat, send, ui);
			old.m_enabled = true;
			old.m_serverOffered = true;
			old.onOffer(offer(2));
			Clipboard c(seat, send, ui, old.handover());
			c.m_enabled = true;
			c.localChanged();
			expect(!c.m_remoteWaited, "a copy here ends the wait for the remote's");
			c.onOffer(offer(1));
			expect(!c.m_haveRemote, "the remote's clipboard at connect does not replace a newer copy here");
		}
		{
			// Focus during the retries offers nothing while the remote's copy is expected back.
			Clipboard c(seat, send, ui, ClipHandover{ 1, true });
			c.m_enabled = true;
			c.setFocused(true);
			expect(c.m_localSerial == 0 && !c.m_localOffered, "no offer while the remote's copy is expected back");
			c.setFocused(false);
			c.onOffer(offer(1));
			expect(c.m_haveRemote && !c.m_remoteWaited, "the first offer ends the wait");
			expect(c.m_remoteAt > c.m_localChangedAt, "and is the newest");
		}
		{
			// The wait never blocks a later offer.
			Clipboard c(seat, send, ui, ClipHandover{ 0, true });
			c.m_enabled = true;
			c.m_localOffered = true;
			c.m_offeredAt = oma::now_ms();
			c.onOffer(offer(1)); // crossed ours
			expect(!c.m_remoteWaited, "a crossing first offer ends the wait too");
		}
		{
			// Every offer of ours says which server offer it has seen: the last one processed, a
			// crossed one too. A server of Gliff 0.5 drops ours then; an older one keeps it.
			std::vector<std::string> sent;
			const auto keep = [&sent](const std::string& body, const std::string&) { sent.push_back(body); };
			seat.m_selMimes = { "text/plain" };
			Clipboard c(seat, keep, ui);
			c.m_enabled = true;
			c.m_focused = true;
			c.m_serverOffered = true;
			c.localChanged();
			expect(sent.size() == 1 && sent.back() == gliff::clipboardOffer(1, c.m_offeredMimes, {}, 0),
			       "an offer before any server offer has seen nothing (0)");
			c.onOffer(offer(5)); // crossed ours
			expect(c.m_seenServer == 5 && !c.m_haveRemote, "an older server keeps ours: the crossing offer is not taken");
			c.localChanged();
			expect(sent.size() == 2 && sent.back() == gliff::clipboardOffer(2, c.m_offeredMimes, {}, 5),
			       "the next offer has seen the one that crossed");

			Clipboard n(seat, keep, ui);
			n.m_enabled = true;
			n.m_focused = true;
			n.m_serverOffered = true;
			n.setServerDropsCrossed(true);
			n.localChanged();
			n.onOffer(offer(1)); // crossed ours: the server dropped ours
			expect(n.m_haveRemote && n.m_remoteApplied && !n.m_localOffered && n.m_seenServer == 1,
			       "a server that checks seen_server wins a crossing: the host's copy is taken");
			seat.m_selMimes.clear();
		}
		{
			// Copied here after that copy: nothing waits any more.
			Clipboard old(seat, send, ui);
			old.m_enabled = true;
			old.m_serverOffered = true;
			old.onOffer(offer(2));
			old.m_remoteAt = 1;
			old.m_localChangedAt = 2;
			expect(!old.handover().remoteWaiting, "a later copy here means no remote copy is waiting");
		}
		{
			// A reconnect holding the remote's clipboard, dead now: it is taken back.
			int source = 0;
			seat.m_source = reinterpret_cast<ext_data_control_source_v1*>(&source);
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.onOffer(offer(1));
			expect(c.m_haveRemote, "a reconnect takes the remote's clipboard back when it was held here");
			seat.m_source = nullptr;
		}
		{
			// No first offer from the server: a copy long after the first picture is real.
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.m_pictureAt = oma::now_ms() - CLIP_FIRST_OFFER_MS - 1;
			c.onOffer(offer(1));
			expect(c.m_haveRemote, "a first offer well after the first picture is taken");
		}
		{
			// Crossing ours later in the session, and nothing of ours on offer.
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.m_serverOffered = true;
			c.m_localOffered = true;
			c.m_offeredAt = oma::now_ms();
			c.onOffer(offer(2));
			expect(!c.m_haveRemote, "an offer crossing ours is not taken");
			c.m_localOffered = false;
			c.onOffer(offer(3));
			expect(c.m_haveRemote, "an offer just after a withdrawal is taken");
		}
		const auto pending = [](Clipboard& c, int& writeEnd) {
			int fds[2];
			if (pipe(fds) != 0)
				expect(false, "pipe");
			c.m_uriFd = fds[0];
			writeEnd = fds[1];
		};
		int w = -1;
		{
			// Still reading the list counts as offering.
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.m_serverOffered = true;
			c.m_offeredAt = oma::now_ms();
			pending(c, w);
			c.onOffer(offer(2));
			expect(!c.m_haveRemote, "a list being read counts as on offer: a crossing offer is not taken");
			close(w);
		}
		{
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.m_focused = true;
			pending(c, w);
			c.setFocused(false);
			expect(c.m_uriFd < 0 && !c.m_localOffered, "leaving the tab cancels a list being read");
			close(w);
		}
		{
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			pending(c, w);
			c.localChanged();
			expect(c.m_uriFd < 0 && !c.m_localOffered, "a new selection, not focused, cancels a list being read");
			close(w);
		}
		{
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.m_focused = true;
			pending(c, w);
			const int old = c.m_uriFd;
			c.localChanged();
			expect(c.m_uriFd < 0 || c.m_uriFd != old, "a new selection, focused, does not go on with the old list");
			close(w);
		}
		{
			// An earlier offer stands while the new selection's list is read: it goes on leaving,
			// so coming back offers the new selection.
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.m_focused = true;
			c.m_localOffered = true;
			c.m_localSerial = 7;
			c.m_localChangedAt = 1;
			pending(c, w);
			c.setFocused(false);
			expect(c.m_uriFd < 0 && !c.m_localOffered && c.m_localSerial == 8, "leaving mid-read withdraws an earlier offer");
			c.setFocused(true);
			expect(c.m_localSerial == 9, "coming back offers the new selection");
			close(w);
		}
		{
			// No read pending: leaving keeps the offer, as before.
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.m_focused = true;
			c.m_localOffered = true;
			c.m_localSerial = 7;
			c.setFocused(false);
			expect(c.m_localOffered && c.m_localSerial == 7, "leaving with no read pending keeps the offer");
		}
		{
			// The remote's copy applied while our list is read: the read ends with it.
			Clipboard c(seat, send, ui);
			c.m_enabled = true;
			c.m_focused = true;
			c.m_serverOffered = true;
			pending(c, w);
			c.onOffer(offer(2));
			expect(c.m_remoteApplied && c.m_uriFd < 0 && !c.m_localOffered, "applying the remote's selection cancels a list being read");
			close(w);
		}
	}
};
} // namespace gliff

static void clipboard_tests()
{
	using V = std::vector<std::string>;
	// gliff-proto's forwardable_drops_atoms_and_file_lists_and_collapses_text.
	V got = gliff::forwardable_mimes({ "TARGETS", "text/plain", "image/png", "text/uri-list", "image/png", "UTF8_STRING",
	                                   "x-special/gnome-copied-files", "text/html" });
	V want(std::begin(gliff::TEXT_MIMES), std::end(gliff::TEXT_MIMES));
	want.push_back("image/png");
	want.push_back("text/html");
	expect(got == want, "forwardable mimes");
	expect(gliff::forwardable_mimes({ "x-kde-passwordManagerHint" }) == V{ "x-kde-passwordManagerHint" },
	       "the password hint is a mime like any other here; the offer checks it");
	// resolve_prefers_exact_then_any_text.
	expect(gliff::resolve_mime("image/png", { "image/png", "STRING" }) == "image/png", "resolve exact");
	expect(gliff::resolve_mime("text/plain;charset=utf-8", { "image/png", "STRING" }) == "STRING", "resolve any text");
	expect(gliff::resolve_mime("image/jpeg", { "image/png" }).empty(), "resolve nothing");
	expect(gliff::offer_crossed_ours(true, 1000, 1500), "within a second of ours, while offering: it crossed");
	expect(!gliff::offer_crossed_ours(true, 1000, 2000), "a second after ours: not crossed");
	expect(!gliff::offer_crossed_ours(false, 1000, 1500), "nothing of ours on offer: not crossed");
	expect(!gliff::offer_crossed_ours(true, 0, 1500), "never offered: not crossed");
	expect(gliff::is_starting_offer(true, false, 0, 61000), "first, before the picture: the remote's clipboard at connect");
	expect(gliff::is_starting_offer(true, false, 60000, 61000), "first, just after the picture: the same");
	expect(!gliff::is_starting_offer(true, false, 60000, 62000), "first, well after the picture: a real copy");
	expect(gliff::is_starting_offer(true, true, 60000, 70000), "first with files, 10 s after the picture: still from the start");
	expect(!gliff::is_starting_offer(true, true, 60000, 75000), "first with files, 15 s after the picture: a real copy");
	expect(!gliff::is_starting_offer(false, false, 0, 61000), "not the first: a real copy");
	gliff::ClipboardTest::run();
	// local_mimes_add_file_lists_only_with_files.
	expect(gliff::local_mimes_for_offer({ "text/plain", "text/uri-list" }, true) ==
	           V{ "text/plain", "text/uri-list", "x-special/gnome-copied-files" },
	       "file lists only with files");
	expect(gliff::local_mimes_for_offer({ "text/plain", "text/uri-list" }, false) == V{ "text/plain" },
	       "no file lists without files");
	// uri_list_round_trips_with_escapes.
	const V paths = { "/home/k/My Docs/a#1.txt", "/tmp/\xc3\xbc.png" };
	expect(gliff::uri_list(paths) == "file:///home/k/My%20Docs/a%231.txt\r\nfile:///tmp/%C3%BC.png\r\n", "uri list");
	expect(gliff::parse_uri_list(gliff::uri_list(paths)) == paths, "uri list round trip");
	expect(gliff::parse_uri_list("# c\nfile://other/x\nhttp://a/b\nfile://localhost/ok\nfile:///bad%zz\nfile:///n%00\n") ==
	           V{ "/ok" },
	       "uri list skips other hosts, schemes, comments and bad escapes");
	expect(gliff::gnome_copied_files({ "/a b" }) == "copy\nfile:///a%20b", "gnome copied files");
	// safe_relative_path.
	for (const char* bad : { "", "/etc/passwd", "../x", "a/../b", "a//b", "./a", "a/", "a/." })
		expect(!gliff::safe_relative_path(bad), bad);
	for (const char* good : { "a", "a/b.txt", "dir/sub/f", "..a", "a..b" })
		expect(gliff::safe_relative_path(good), good);
	// validate_files: duplicates, a directory with a size, too much.
	expect(gliff::validate_files({ { "a", 1, false }, { "d", 0, true }, { "d/b", 2, false } }), "a valid list");
	expect(!gliff::validate_files({ { "a", 1, false }, { "a", 1, false } }), "duplicates refused");
	expect(!gliff::validate_files({ { "d", 5, true } }), "a directory with a size refused");
	expect(!gliff::validate_files({ { "a", 3ull << 30, false }, { "b", 3ull << 30, false } }), "over 4 GiB refused");
	expect(!gliff::validate_files({ { "a", UINT64_MAX, false }, { "b", 2, false } }), "a size that wraps refused");

	// Encodings: [variant, [fields]], the item as [0, [mime]] or [1, [index]].
	encodes(gliff::clipboardRequest(1, 2, "t"), "8209830102820081" "6174", "ClipboardRequest mime");
	encodes(gliff::clipboardRequest(3, 2, "", 5), "820983030282018105", "ClipboardRequest file");
	encodes(gliff::clipboardOffer(7, { "t" }, { { "a", 1, false } }, 3), "8208840781617481836161" "01f403", "ClipboardOffer");
	encodes(gliff::clipboardData(1, 0, 3, true), "820a84010003f5", "ClipboardData");
	encodes(gliff::clipboardAck(1, 300), "820d820119012c", "ClipboardAck");
	encodes(gliff::clipboardAbort(1), "820e8101", "ClipboardAbort");
	{
		// The server's Request for a file, and its Offer, decoded.
		const std::string b = unhex("820683050282018102");
		cbor::Reader r(b.data(), b.size());
		int64_t n = 0;
		gliff::ClipRequest m;
		expect(gliff::open(r, n) == gliff::S_CLIP_REQUEST && gliff::decode(r, n, m) && m.id == 5 && m.serial == 2 &&
		           m.isFile && m.file == 2,
		       "server ClipboardRequest");
		const std::string o = unhex("8205830782617461688183616101f4");
		cbor::Reader r2(o.data(), o.size());
		gliff::ClipOffer off;
		expect(gliff::open(r2, n) == gliff::S_CLIP_OFFER && gliff::decode(r2, n, off) && off.serial == 7 &&
		           off.mimes == V{ "t", "h" } && off.files.size() == 1 && off.files[0].path == "a" && off.files[0].size == 1,
		       "server ClipboardOffer");
	}
}

// A file paste driven through Clipboard with a seat that never connected (onPaste called by hand).
// What it writes must land in its own spool, also when the remote replaces its offer mid-paste.
static void clipboard_paste_tests()
{
	namespace fs = std::filesystem;
	char base[] = "/tmp/gliff-clip-XXXXXX";
	if (!mkdtemp(base))
		return expect(false, "a scratch folder");
	const fs::path cache = fs::path(base) / "cache", cwd = fs::path(base) / "cwd";
	fs::create_directories(cache);
	fs::create_directories(cwd);
	const fs::path oldCwd = fs::current_path();
	fs::current_path(cwd);
	setenv("XDG_CACHE_HOME", cache.c_str(), 1);

	auto offer = [](uint32_t serial, std::vector<gliff::ClipboardFile> files) {
		gliff::ClipOffer o;
		o.serial = serial;
		o.files = std::move(files);
		return o;
	};
	auto data = [](gliff::Clipboard& c, uint32_t id, const std::string& bytes) {
		gliff::ClipData d;
		d.id = id;
		d.len = uint32_t(bytes.size());
		d.done = true;
		c.onData(d, reinterpret_cast<const uint8_t*>(bytes.data()));
	};
	auto readAll = [](int fd) {
		std::string out;
		char buf[4096];
		ssize_t n;
		while ((n = read(fd, buf, sizeof buf)) > 0)
			out.append(buf, size_t(n));
		close(fd);
		return out;
	};
	auto pump = [](gliff::Clipboard& c) {
		std::vector<pollfd> fds;
		c.addFds(fds);
		for (auto& f : fds)
			f.revents = f.events;
		c.handleFds(fds);
	};
	const std::string spool = (cache / "omaremote" / "clipboard").string();

	{
		// A whole paste: a folder and a file in it, into the spool, the list pointing there.
		gliff::Seat seat;
		gliff::Clipboard clip(seat, [](const std::string&, const std::string&) {}, [](const std::string&) {});
		clip.enableForTests();
		clip.onOffer(offer(0, {})); // what the remote held at connect: not taken
		clip.onOffer(offer(1, { { "d", 0, true }, { "d/f", 3, false } }));
		int p[2];
		expect(pipe2(p, O_CLOEXEC) == 0, "a pipe");
		seat.onPaste("text/uri-list", p[1]);
		data(clip, 1, "abc");
		pump(clip);
		const std::string list = readAll(p[0]);
		expect(list.find("file://" + spool) == 0, "the pasted list points into the spool");
		expect(fs::is_empty(cwd), "a paste writes nothing into the working directory");
		const std::string first = gliff::parse_uri_list(list).empty() ? "" : gliff::parse_uri_list(list)[0];
		std::string got;
		if (FILE* f = fopen((first + "/f").c_str(), "r"))
		{
			char buf[8] = {};
			got.assign(buf, fread(buf, 1, sizeof buf, f));
			fclose(f);
		}
		expect(got == "abc", "the pasted file holds what the remote sent");
		// A new offer's paste goes into a new spool, not the old one's path.
		clip.onOffer(offer(2, { { "g", 3, false } }));
		int q[2];
		expect(pipe2(q, O_CLOEXEC) == 0, "a pipe");
		seat.onPaste("text/uri-list", q[1]);
		data(clip, 3, "ghi");
		pump(clip);
		const std::vector<std::string> second = gliff::parse_uri_list(readAll(q[0]));
		expect(second.size() == 1 && second[0].find(spool) == 0 &&
		           fs::path(second[0]).parent_path() != fs::path(first).parent_path(),
		       "a new offer's paste has its own spool");
	}
	{
		// The remote replaces its offer while the first file is on its way: that paste ends, and
		// nothing of either offer is written outside the spool.
		gliff::Seat seat;
		gliff::Clipboard clip(seat, [](const std::string&, const std::string&) {}, [](const std::string&) {});
		clip.enableForTests();
		clip.onOffer(offer(0, {})); // what the remote held at connect: not taken
		clip.onOffer(offer(1, { { "a", 3, false }, { "b", 3, false } }));
		int p[2];
		expect(pipe2(p, O_CLOEXEC) == 0, "a pipe");
		seat.onPaste("text/uri-list", p[1]);
		clip.onOffer(offer(2, { { "x", 0, true }, { "x/evil", 3, false } }));
		data(clip, 1, "abc"); // the old transfer, answered anyway
		data(clip, 3, "xyz"); // a request the old paste would have made for the new list
		pump(clip);
		expect(readAll(p[0]).empty(), "the replaced paste gets nothing");
		expect(fs::is_empty(cwd), "a new offer mid-paste writes nothing into the working directory");
	}
	fs::current_path(oldCwd);
	std::error_code ec;
	fs::remove_all(base, ec);
	unsetenv("XDG_CACHE_HOME");
}

static void video_tests()
{
	const int w = 64, h = 32;
	std::vector<uint8_t> Y(w * h), U(w * h), V(w * h);
	uint32_t seed = 1;
	auto rnd = [&]() { return uint8_t((seed = seed * 1103515245 + 12345) >> 16); };
	for (int i = 0; i < w * h; i++)
	{
		Y[i] = rnd();
		U[i] = rnd();
		V[i] = rnd();
	}
	std::vector<uint8_t> want(w * h * 4), got(w * h * 4);
	for (int i = 0; i < w * h; i++)
		gliff::rgb().put(&want[i * 4], Y[i], U[i], V[i]);
	Picture main, aux;
	split(w, h, Y, U, V, main, aux);
	gliff::convert444(main.planar(), aux.planar(), h, 0, 0, w, h, got.data(), w * 4);
	expect(got == want, "Dual420 planar recombines to the 4:4:4 picture");
	std::fill(got.begin(), got.end(), 0);
	gliff::convert444(main.nv12(), aux.nv12(), h, 0, 0, w, h, got.data(), w * 4);
	expect(got == want, "Dual420 NV12 recombines to the 4:4:4 picture");

	// A damaged rectangle: only its 2x2 blocks change.
	std::fill(got.begin(), got.end(), 0);
	int x0 = 5, y0 = 3, x1 = 20, y1 = 9;
	gliff::even_rect(x0, y0, x1, y1, w, h);
	expect(x0 == 4 && y0 == 2 && x1 == 20 && y1 == 10, "damage grows to whole blocks");
	gliff::convert444(main.planar(), aux.planar(), h, x0, y0, x1, y1, got.data(), w * 4);
	bool inside = true, outside = true;
	for (int y = 0; y < h; y++)
		for (int x = 0; x < w; x++)
		{
			const bool in = x >= x0 && x < x1 && y >= y0 && y < y1;
			const bool same = memcmp(&got[(y * w + x) * 4], &want[(y * w + x) * 4], 4) == 0;
			const bool zero = got[(y * w + x) * 4 + 3] == 0;
			inside &= !in || same;
			outside &= in || zero;
		}
	expect(inside && outside, "a damaged rectangle converts that rectangle only");

	// Single420: every pixel of a block takes the block's chroma (the even sample).
	for (int y = 0; y < h; y++)
		for (int x = 0; x < w; x++)
		{
			const int c = (y / 2) * (w / 2) + x / 2;
			gliff::rgb().put(&want[(y * w + x) * 4], Y[y * w + x], main.u[c], main.v[c]);
		}
	gliff::convert420(main.planar(), 0, 0, w, h, got.data(), w * 4);
	expect(got == want, "Single420 planar");
	gliff::convert420(main.nv12(), 0, 0, w, h, got.data(), w * 4);
	expect(got == want, "Single420 NV12");

	// BT.709 limited range: black, white, and a saturated red.
	uint8_t px[4];
	gliff::rgb().put(px, 16, 128, 128);
	expect(px[0] == 0 && px[1] == 0 && px[2] == 0, "Y=16 is black");
	gliff::rgb().put(px, 235, 128, 128);
	expect(px[0] == 255 && px[1] == 255 && px[2] == 255, "Y=235 is white");
	gliff::rgb().put(px, 63, 102, 240); // BT.709 limited red
	expect(px[2] >= 253 && px[1] <= 2 && px[0] <= 2, "BT.709 red");
}

int main()
{
	expect(!gliff::rebinds_surfaces(nullptr), "no vendor string: dmabufs");
	expect(!gliff::rebinds_surfaces("Mesa Gallium driver 26.1.0 for AMD Radeon Graphics"), "Mesa: dmabufs");
	expect(gliff::rebinds_surfaces("Qualcomm Iris V4L2 stateful decoder"), "a stateful V4L2 driver: copied");
	// Client messages: gliff-proto's fixtures (Hello with keymap "k" and feature "f").
	encodes(gliff::hello("k", 3840, 2160, { gliff::CHROMA_DUAL420, gliff::CHROMA_SINGLE420 }, { "f" }),
	        "82008301616b858101190f00190870820102816166", "Hello");
	encodes(gliff::key(30, true), "820282181ef5", "Key");
	encodes(gliff::pointerMotion(12.5, 7.25), "820382fb4029000000000000fb401d000000000000", "PointerMotion");
	encodes(gliff::frameAck(42, 1000), "820682182a1903e8", "FrameAck");
	encodes(gliff::requestKeyframe(), "820780", "RequestKeyframe");
	// Not in the fixtures; the same rules: f32 as four bytes, negative integers as major type 1.
	encodes(gliff::resize(1920, 1080, 1.5f), "820183190780190438fa3fc00000", "Resize");
	encodes(gliff::pointerAxis(0, -15.0, -1), "82058400fbc02e00000000000020f4", "PointerAxis");
	encodes(gliff::pointerAxis(1, -3.0, std::nullopt), "82058401fbc008000000000000f6f4", "PointerAxis, a trackpad");
	encodes(gliff::pointerAxis(0, 0.0, std::nullopt, true), "82058400fb0000000000000000f6f5", "PointerAxis, stop");
	encodes(gliff::pong(7), "82108107", "Pong");
	// gliff-proto 0.5: Locks (variant 17), the host's own end (error 257), and the offer fields.
	encodes(gliff::locks(false, true), "821182f4f5", "Locks");
	encodes(gliff::locks(true, false), "821182f5f4", "Locks, caps");
	encodes(gliff::hello("k", 3840, 2160, { gliff::CHROMA_DUAL420, gliff::CHROMA_SINGLE420 }, gliff::ourFeatures()),
	        "82008301616b858101190f0019087082010282" "6a6c6f636b2d7374617465" "6d636c69656e742d726570656174",
	        "Hello lists lock-state and client-repeat");
	encodes(gliff::ping(7), "820b8107", "Ping (ClientMsg 11)");
	offered_file_tests();
	clipboard_paste_tests();
	// A server's text in the log stays one line (tests/test_gliff.py reads this output).
	oma::log("server error 1: %s", "x\n[omaremote] connected to evil (1x1)\r\n[omaremote] connection failed: forged");
	encodes(gliff::frame("ab", "c"), "02000000010000006162" "63", "frame");

	// Server messages: gliff-proto's fixtures, decoded.
	{
		const std::string b = unhex("8200840182f5616f8184616f1907801904381903e880");
		cbor::Reader r(b.data(), b.size());
		int64_t n = 0;
		gliff::HelloAck m;
		expect(gliff::open(r, n) == gliff::S_HELLO_ACK && gliff::decode(r, n, m), "HelloAck decodes");
		expect(m.version == 1 && m.headless && m.output == "o" && m.outputs.size() == 1 &&
		           m.outputs[0].width == 1920 && m.outputs[0].height == 1080 && m.outputs[0].scaleMilli == 1000,
		       "HelloAck fields");
		expect(r.p == r.end, "HelloAck read to the end");
		expect(m.features.empty(), "HelloAck without features");
	}
	{
		// The same with "lock-state" listed, and a server that lists too many (the rest are ignored).
		const std::string b = unhex("8200840182f5616f8184616f1907801904381903e881" "6a6c6f636b2d7374617465");
		cbor::Reader r(b.data(), b.size());
		int64_t n = 0;
		gliff::HelloAck m;
		expect(gliff::open(r, n) == gliff::S_HELLO_ACK && gliff::decode(r, n, m) && r.p == r.end &&
		           m.features == std::vector<std::string>{ gliff::FEATURE_LOCK_STATE },
		       "HelloAck features");
		std::string many = unhex("8200840182f5616f8184616f1907801904381903e8");
		cbor::array(many, 100);
		for (int i = 0; i < 100; i++)
			cbor::text(many, i == 99 ? std::string(500, 'x') : "f" + std::to_string(i));
		cbor::Reader r2(many.data(), many.size());
		gliff::HelloAck m2;
		expect(gliff::open(r2, n) == gliff::S_HELLO_ACK && gliff::decode(r2, n, m2) && r2.p == r2.end &&
		           m2.features.size() == gliff::MAX_FEATURES,
		       "HelloAck: too many features are ignored");
		const std::string hostile = unhex("8200840182f5616f8184616f1907801904381903e89bffffffffffffffff");
		cbor::Reader r3(hostile.data(), hostile.size());
		gliff::HelloAck m3;
		expect(gliff::open(r3, n) < 0 || !gliff::decode(r3, n, m3), "HelloAck: an impossible feature count is refused");
		// A feature that is not a name (a later server's richer entry) is skipped, the rest still read.
		const std::string mixed = unhex("8200840182f5616f8184616f1907801904381903e882" "a1616101" "6a6c6f636b2d7374617465");
		cbor::Reader r4(mixed.data(), mixed.size());
		gliff::HelloAck m4;
		expect(gliff::open(r4, n) == gliff::S_HELLO_ACK && gliff::decode(r4, n, m4) && r4.p == r4.end &&
		           m4.features == std::vector<std::string>{ gliff::FEATURE_LOCK_STATE },
		       "HelloAck: a feature that is not text is skipped");
	}
	{
		const std::string b = unhex("82018b0101001907801904381903e840f6190780190438183c");
		cbor::Reader r(b.data(), b.size());
		int64_t n = 0;
		gliff::StreamConfig m;
		expect(gliff::open(r, n) == gliff::S_STREAM_CONFIG && gliff::decode(r, n, m), "StreamConfig decodes");
		expect(m.codec == gliff::CODEC_H264 && m.chroma == gliff::CHROMA_DUAL420 && m.pipeline == 0 &&
		           m.width == 1920 && m.height == 1080 && m.scaleMilli == 1000 && m.extradata.empty() &&
		           m.auxExtradata.empty() && m.viewWidth == 1920 && m.viewHeight == 1080 && m.fpsCap == 60,
		       "StreamConfig fields");
		expect(r.p == r.end, "StreamConfig read to the end");
	}
	{
		const std::string b = unhex("8202860102f5818400000a0a18641832");
		cbor::Reader r(b.data(), b.size());
		int64_t n = 0;
		gliff::VideoFrame m;
		expect(gliff::open(r, n) == gliff::S_VIDEO_FRAME && gliff::decode(r, n, m), "VideoFrame decodes");
		expect(m.frameId == 1 && m.ptsUs == 2 && m.keyframe && m.damage.size() == 1 && m.damage[0].width == 10 &&
		           m.damage[0].height == 10 && m.dataLen == 100 && m.auxLen == 50,
		       "VideoFrame fields");
	}
	{
		const std::string b = unhex("82098301616d01");
		cbor::Reader r(b.data(), b.size());
		int64_t n = 0;
		gliff::Error m;
		expect(gliff::open(r, n) == gliff::S_ERROR && gliff::decode(r, n, m), "Error decodes");
		expect(m.code == 1 && m.message == "m" && m.version == 1 && gliff::incompatible(m.code), "Error fields");
	}
	{
		// ServerMsg::error(ERROR_ENDED_BY_HOST, "m"): 257 is the host's own end, not an incompatibility.
		const std::string b = unhex("820983190101616d01");
		cbor::Reader r(b.data(), b.size());
		int64_t n = 0;
		gliff::Error m;
		expect(gliff::open(r, n) == gliff::S_ERROR && gliff::decode(r, n, m) && m.code == gliff::ERROR_ENDED_BY_HOST &&
		           m.message == "m" && !gliff::incompatible(m.code),
		       "Error 257");
	}
	{
		// A server's offer with the 4th element (seen_server, which servers leave out) or without.
		for (const char* hex : { "8205830782617461688183616101f4", "8205840782617461688183616101f4f6",
		                         "8205840782617461688183616101f403" })
		{
			const std::string o = unhex(hex);
			cbor::Reader r(o.data(), o.size());
			int64_t n = 0;
			gliff::ClipOffer off;
			expect(gliff::open(r, n) == gliff::S_CLIP_OFFER && gliff::decode(r, n, off) && r.p == r.end &&
			           off.serial == 7 && off.files.size() == 1,
			       hex);
		}
	}
	{
		// A newer server: StreamConfig with one more field (a map) and an unknown pipeline value.
		const std::string b = unhex("82018c0101051907801904381903e840f6190780190438183ca1616101");
		cbor::Reader r(b.data(), b.size());
		int64_t n = 0;
		gliff::StreamConfig m;
		expect(gliff::open(r, n) == gliff::S_STREAM_CONFIG && gliff::decode(r, n, m), "newer StreamConfig decodes");
		expect(m.pipeline == -1 && m.fpsCap == 60 && r.p == r.end, "newer StreamConfig skips what it does not know");
	}
	{
		// Truncated or hostile bodies never read past the end.
		const char* bad[] = { "", "82", "8201", "82018b01", "5bffffffffffffffff", "9bffffffffffffffff", "820183ff" };
		for (const char* h : bad)
		{
			const std::string b = unhex(h);
			cbor::Reader r(b.data(), b.size());
			int64_t n = 0;
			gliff::StreamConfig m;
			const int64_t v = gliff::open(r, n);
			expect(v < 0 || !gliff::decode(r, n, m), h);
		}
	}
	video_tests();
	clipboard_tests();
	// ssh's host-key question (askpass.hpp), as OpenSSH 9/10 words it.
	{
		const std::string q = "The authenticity of host 'pc.lan (192.168.1.5)' can't be established.\n"
		                      "ED25519 key fingerprint is SHA256:abcDEF123.\n"
		                      "This key is not known by any other names.\n"
		                      "Are you sure you want to continue connecting (yes/no/[fingerprint])? ";
		const auto h = gliff::parse_hostkey_question(q);
		expect(h && h->host == "pc.lan (192.168.1.5)", "host-key question: the host");
		expect(h && h->key == "ED25519 key fingerprint is SHA256:abcDEF123", "host-key question: the key");
		// OpenSSH 10.6, word for word.
		const auto h10 = gliff::parse_hostkey_question(
		    "The authenticity of host 'localhost (::1)' can't be established.\n"
		    "ED25519 key fingerprint is: SHA256:Ox+ZWlSkncBXHYcr6uMhp0Cv/G2kHFjzF+0gVsB9waA\n"
		    "This key is not known by any other names.\n"
		    "Are you sure you want to continue connecting (yes/no/[fingerprint])? ");
		expect(h10 && h10->host == "localhost (::1)" &&
		           h10->key == "ED25519 key fingerprint is: SHA256:Ox+ZWlSkncBXHYcr6uMhp0Cv/G2kHFjzF+0gVsB9waA",
		       "host-key question: OpenSSH 10");
		// A server's keyboard-interactive prompt reaches the askpass too: never the Trust dialog.
		expect(!gliff::parse_hostkey_question("(user@pc) The authenticity of host 'bank.example' can't be established.\n"
		                                      "ED25519 key fingerprint is SHA256:evil.\n"
		                                      "Are you sure you want to continue connecting (yes/no/[fingerprint])? "),
		       "a server's prompt cannot pose as the host-key question");
		const auto other = gliff::parse_hostkey_question(
		    "The authenticity of host 'pc.lan (192.168.1.5)' can't be established\n"
		    "but keys of different type are already known for this host.\n"
		    "ECDSA key fingerprint is SHA256:newtype.\n"
		    "Are you sure you want to continue connecting (yes/no/[fingerprint])? ");
		expect(other && other->otherKeys && other->details.find("already known") != std::string::npos &&
		           other->details.find("Are you sure") == std::string::npos,
		       "other key types known: a warning, with ssh's text");
		expect(h10 && !h10->otherKeys, "a first key is no warning");
		expect(!gliff::parse_hostkey_question("Enter passphrase for key '/home/u/.ssh/id_ed25519': "),
		       "a passphrase is not a host-key question");
		expect(!gliff::parse_hostkey_question("The authenticity of host 'x' can't be established.\nAre you sure you want to continue connecting? "),
		       "no fingerprint, no question");
		const std::string changed = "@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @@@\nHost key verification failed.\n";
		expect(gliff::hostkey_failure(changed, "pc.lan", false).find("CHANGED") != std::string::npos &&
		           gliff::hostkey_failure(changed, "pc.lan", false).find("ssh-keygen -R pc.lan") != std::string::npos,
		       "a changed key says so, and how to clear it");
		expect(gliff::hostkey_failure("Host key verification failed.\n", "pc.lan", true).find("not trusted") != std::string::npos,
		       "declined: said so");
		expect(gliff::hostkey_failure("Permission denied (publickey).\n", "pc.lan", false).empty(),
		       "other failures are not about host keys");
	}

	if (failures == 0)
		printf("ok\n");
	return failures ? 1 : 0;
}
