// rdp-clip-test: the far side of the clipboard for tests/test_rdp_clip.py.
//
//   rdp-clip-test png2dib|dib2png       converts stdin to stdout
//   rdp-clip-test windows|unix <path>   a file's path the other way ("refused" when unsafe)
//   rdp-clip-test serve <port> <cert> <key> <folder>
//
// serve is an RDP server without a picture. Lines on stdin drive its clipboard as a Windows desktop
// would, lines on stdout say what the client did:
//   offer [text=<file>] [dib=<file>] [png=<file>] [files=<folder>] [nosize] [nofiles]   a copy there
//   get <format id>                         a paste there: "got <bytes>" (in <folder>/got) or "got failed"
//   file <stream> <index> size              "size <stream> <bytes>"
//   file <stream> <index> <from> <length>   "part <stream> <bytes>" (in <folder>/part-<stream>)
//   delay <ms>                              before every part of a file it gives
//   drop                                    the connection breaks (the client may come back)
//   short <bytes>                           never more than this of a file per answer
#include "clip.hpp"

#include <freerdp/channels/channels.h>
#include <freerdp/channels/cliprdr.h>
#include <freerdp/channels/wtsvc.h>
#include <freerdp/crypto/certificate.h>
#include <freerdp/crypto/privatekey.h>
#include <freerdp/freerdp.h>
#include <freerdp/listener.h>
#include <freerdp/peer.h>
#include <freerdp/server/cliprdr.h>
#include <freerdp/utils/cliprdr_utils.h>
#include <winpr/shell.h>
#include <winpr/ssl.h>
#include <winpr/string.h>
#include <winpr/synch.h>
#include <winpr/wtsapi.h>

#include <sys/socket.h>

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <mutex>
#include <sstream>
#include <thread>
#include <vector>

namespace fs = std::filesystem;

static std::string slurp(const std::string& path)
{
	std::ifstream f(path, std::ios::binary);
	return { std::istreambuf_iterator<char>(f), {} };
}

static std::string cert, key, folder;
static std::mutex mutex;
static CliprdrServerContext* clip = nullptr;
static std::string text, dib, png, list;
static std::vector<std::string> paths; // of the files offered, by index
static std::atomic<int> delayMs = 0;
static std::atomic<unsigned> shortTo = 0;
static std::atomic<int> sock = -1;

static void say(const std::string& line)
{
	static std::mutex m;
	std::lock_guard<std::mutex> l(m);
	std::cout << line << std::endl;
}

static UINT formats(CliprdrServerContext* c, const CLIPRDR_FORMAT_LIST* l)
{
	CLIPRDR_FORMAT_LIST_RESPONSE r = {};
	r.common.msgType = CB_FORMAT_LIST_RESPONSE;
	r.common.msgFlags = CB_RESPONSE_OK;
	std::string line = "formats";
	for (UINT32 i = 0; i < l->numFormats; i++)
		line += " " + std::to_string(l->formats[i].formatId) + (l->formats[i].formatName ? ":" + std::string(l->formats[i].formatName) : "");
	const UINT rc = c->ServerFormatListResponse(c, &r);
	say(line);
	return rc;
}

static UINT wantsData(CliprdrServerContext* c, const CLIPRDR_FORMAT_DATA_REQUEST* q)
{
	std::string data;
	{
		std::lock_guard<std::mutex> l(mutex);
		data = q->requestedFormatId == CF_UNICODETEXT ? text : q->requestedFormatId == CF_DIB ? dib : q->requestedFormatId == 0xC100 ? png
		       : q->requestedFormatId == 0xC101                                               ? list
		                                                                                      : std::string();
	}
	say("asked " + std::to_string(q->requestedFormatId));
	CLIPRDR_FORMAT_DATA_RESPONSE r = {};
	r.common.msgType = CB_FORMAT_DATA_RESPONSE;
	r.common.msgFlags = data.empty() ? CB_RESPONSE_FAIL : CB_RESPONSE_OK;
	r.common.dataLen = UINT32(data.size());
	r.requestedFormatData = reinterpret_cast<const BYTE*>(data.data());
	return c->ServerFormatDataResponse(c, &r);
}

static UINT data(CliprdrServerContext*, const CLIPRDR_FORMAT_DATA_RESPONSE* r)
{
	if (!(r->common.msgFlags & CB_RESPONSE_OK))
		say("got failed");
	else
	{
		std::ofstream(folder + "/got", std::ios::binary).write(reinterpret_cast<const char*>(r->requestedFormatData), r->common.dataLen);
		say("got " + std::to_string(r->common.dataLen));
	}
	return CHANNEL_RC_OK;
}

static UINT wantsFile(CliprdrServerContext* c, const CLIPRDR_FILE_CONTENTS_REQUEST* q)
{
	std::string path;
	{
		std::lock_guard<std::mutex> l(mutex);
		if (q->listIndex < paths.size())
			path = paths[q->listIndex];
	}
	std::string out;
	bool ok = false;
	std::error_code ec;
	if (q->dwFlags & FILECONTENTS_SIZE)
	{
		const uint64_t size = fs::file_size(path, ec);
		ok = !ec;
		out.assign(reinterpret_cast<const char*>(&size), 8);
		say("asked size " + std::to_string(q->listIndex));
	}
	else
	{
		std::this_thread::sleep_for(std::chrono::milliseconds(delayMs));
		std::ifstream f(path, std::ios::binary);
		f.seekg(std::streamoff(uint64_t(q->nPositionHigh) << 32 | q->nPositionLow));
		out.resize(shortTo ? std::min<unsigned>(shortTo, q->cbRequested) : q->cbRequested);
		f.read(out.data(), std::streamsize(out.size()));
		out.resize(size_t(f.gcount()));
		ok = !path.empty();
		static std::atomic<int> parts = 0;
		if (!parts++)
			say("asked contents");
	}
	CLIPRDR_FILE_CONTENTS_RESPONSE r = {};
	r.common.msgType = CB_FILECONTENTS_RESPONSE;
	r.common.msgFlags = ok ? CB_RESPONSE_OK : CB_RESPONSE_FAIL;
	r.streamId = q->streamId;
	r.cbRequested = UINT32(out.size());
	r.requestedData = reinterpret_cast<const BYTE*>(out.data());
	return c->ServerFileContentsResponse(c, &r);
}

static UINT file(CliprdrServerContext*, const CLIPRDR_FILE_CONTENTS_RESPONSE* r)
{
	const std::string id = std::to_string(r->streamId);
	if (!(r->common.msgFlags & CB_RESPONSE_OK))
		say("part " + id + " failed");
	else if (r->streamId >= 1000) // the test's own habit: streams from 1000 ask for sizes
		say("size " + id + " " + std::to_string(r->cbRequested == 8 ? *reinterpret_cast<const uint64_t*>(r->requestedData) : 0));
	else
	{
		std::ofstream(folder + "/part-" + id, std::ios::binary).write(reinterpret_cast<const char*>(r->requestedData), r->cbRequested);
		say("part " + id + " " + std::to_string(r->cbRequested));
	}
	return CHANNEL_RC_OK;
}

static void offer(std::istringstream& in)
{
	std::lock_guard<std::mutex> l(mutex);
	text.clear(), dib.clear(), png.clear(), list.clear(), paths.clear();
	std::string word, from;
	bool noSize = false;
	while (in >> word)
	{
		const size_t eq = word.find('=');
		const std::string name = word.substr(0, eq), value = eq == std::string::npos ? "" : word.substr(eq + 1);
		if (name == "text")
		{
			const std::string utf8 = slurp(value);
			size_t n = 0;
			WCHAR* w = ConvertUtf8NToWCharAlloc(utf8.data(), utf8.size(), &n);
			text.assign(reinterpret_cast<char*>(w), (n + 1) * 2);
			free(w);
		}
		else if (name == "dib")
			dib = slurp(value);
		else if (name == "png")
			png = slurp(value);
		else if (name == "files")
			from = value;
		else if (name == "raw") // a file list as it is, names and all
			list = slurp(value);
		else if (name == "nosize")
			noSize = true;
	}
	if (!from.empty())
	{
		std::vector<FILEDESCRIPTORW> all;
		std::vector<fs::path> found;
		for (const auto& e : fs::recursive_directory_iterator(from))
			found.push_back(e.path());
		std::sort(found.begin(), found.end());
		for (const auto& p : found)
		{
			FILEDESCRIPTORW d = {};
			const std::string rel = oma::windows_path(fs::relative(p, from).string());
			size_t n = 0;
			WCHAR* w = ConvertUtf8NToWCharAlloc(rel.data(), rel.size(), &n);
			memcpy(d.cFileName, w, n * 2);
			free(w);
			d.dwFlags = FD_ATTRIBUTES;
			if (fs::is_directory(p))
				d.dwFileAttributes = FILE_ATTRIBUTE_DIRECTORY;
			else if (!noSize)
			{
				d.dwFlags |= FD_FILESIZE;
				d.nFileSizeLow = DWORD(fs::file_size(p));
				d.nFileSizeHigh = DWORD(fs::file_size(p) >> 32);
			}
			all.push_back(d);
			paths.push_back(p.string());
		}
		BYTE* bytes = nullptr;
		UINT32 size = 0;
		if (cliprdr_serialize_file_list_ex(CB_STREAM_FILECLIP_ENABLED, all.data(), UINT32(all.size()), &bytes, &size) == CHANNEL_RC_OK)
			list.assign(reinterpret_cast<char*>(bytes), size);
		free(bytes);
	}
	std::vector<CLIPRDR_FORMAT> f;
	char pngName[] = "PNG", filesName[] = "FileGroupDescriptorW", contents[] = "FileContents", html[] = "HTML Format";
	if (!list.empty())
	{
		f.push_back({ 0xC101, filesName });
		f.push_back({ 0xC102, contents });
	}
	if (!png.empty())
		f.push_back({ 0xC100, pngName });
	if (!dib.empty())
		f.push_back({ CF_DIB, nullptr });
	if (!text.empty())
	{
		f.push_back({ 0xC103, html });
		f.push_back({ CF_UNICODETEXT, nullptr });
	}
	CLIPRDR_FORMAT_LIST out = {};
	out.common.msgType = CB_FORMAT_LIST;
	out.numFormats = UINT32(f.size());
	out.formats = f.data();
	if (clip)
		(void)clip->ServerFormatList(clip, &out);
}

static void commands()
{
	std::string line;
	while (std::getline(std::cin, line))
	{
		std::istringstream in(line);
		std::string cmd;
		in >> cmd;
		if (cmd == "offer")
			offer(in);
		else if (cmd == "delay" || cmd == "short")
		{
			int n = 0;
			in >> n;
			if (cmd == "delay")
				delayMs = n;
			else
				shortTo = unsigned(n);
		}
		else if (cmd == "drop")
			shutdown(sock, SHUT_RDWR);
		else if (cmd == "get" && clip)
		{
			CLIPRDR_FORMAT_DATA_REQUEST r = {};
			r.common.msgType = CB_FORMAT_DATA_REQUEST;
			in >> r.requestedFormatId;
			(void)clip->ServerFormatDataRequest(clip, &r);
		}
		else if (cmd == "file" && clip)
		{
			CLIPRDR_FILE_CONTENTS_REQUEST r = {};
			r.common.msgType = CB_FILECONTENTS_REQUEST;
			std::string from;
			in >> r.streamId >> r.listIndex >> from;
			r.dwFlags = from == "size" ? FILECONTENTS_SIZE : FILECONTENTS_RANGE;
			r.cbRequested = 8;
			if (from != "size")
			{
				r.nPositionLow = UINT32(std::stoull(from));
				in >> r.cbRequested;
			}
			(void)clip->ServerFileContentsRequest(clip, &r);
		}
	}
	_exit(0);
}

static BOOL accepted(freerdp_listener*, freerdp_peer* peer)
{
	std::thread([peer] {
		sock = peer->sockfd;
		peer->ContextSize = sizeof(rdpContext);
		if (!freerdp_peer_context_new(peer))
			return;
		rdpSettings* s = peer->context->settings;
		HANDLE vcm = WTSOpenServerA(reinterpret_cast<LPSTR>(peer->context));
		bool ok = freerdp_settings_set_pointer_len(s, FreeRDP_RdpServerCertificate, freerdp_certificate_new_from_file(cert.c_str()), 1) &&
		          freerdp_settings_set_pointer_len(s, FreeRDP_RdpServerRsaKey, freerdp_key_new_from_file(key.c_str()), 1) &&
		          freerdp_settings_set_bool(s, FreeRDP_RdpSecurity, FALSE) && freerdp_settings_set_bool(s, FreeRDP_NlaSecurity, FALSE) &&
		          freerdp_settings_set_bool(s, FreeRDP_TlsSecurity, TRUE) && freerdp_settings_set_uint32(s, FreeRDP_ColorDepth, 32);
		peer->PostConnect = [](freerdp_peer*) -> BOOL { return TRUE; };
		peer->Activate = [](freerdp_peer*) -> BOOL { return TRUE; };
		ok = ok && peer->Initialize(peer);
		CliprdrServerContext* mine = nullptr;
		while (ok)
		{
			HANDLE events[32] = {};
			DWORD n = peer->GetEventHandles(peer, events, 31);
			events[n++] = WTSVirtualChannelManagerGetEventHandle(vcm);
			if (n == 1 || WaitForMultipleObjects(n, events, FALSE, INFINITE) == WAIT_FAILED || !peer->CheckFileDescriptor(peer) ||
			    !WTSVirtualChannelManagerCheckFileDescriptor(vcm))
				break;
			if (!mine && peer->activated && WTSVirtualChannelManagerIsChannelJoined(vcm, CLIPRDR_SVC_CHANNEL_NAME))
			{
				mine = cliprdr_server_context_new(vcm);
				mine->rdpcontext = peer->context;
				mine->useLongFormatNames = TRUE;
				mine->streamFileClipEnabled = !getenv("NO_FILES");
				mine->fileClipNoFilePaths = TRUE;
				mine->canLockClipData = TRUE;
				mine->autoInitializationSequence = TRUE;
				mine->ClientFormatList = formats;
				mine->ClientFormatDataRequest = wantsData;
				mine->ClientFormatDataResponse = data;
				mine->ClientFileContentsRequest = wantsFile;
				mine->ClientFileContentsResponse = file;
				if (mine->Start(mine) != CHANNEL_RC_OK)
					break;
				std::lock_guard<std::mutex> l(mutex);
				clip = mine;
				say("client");
			}
		}
		say("client gone");
		std::lock_guard<std::mutex> l(mutex);
		if (clip == mine)
			clip = nullptr;
		if (mine)
		{
			mine->Stop(mine);
			cliprdr_server_context_free(mine);
		}
		peer->Disconnect(peer);
		WTSCloseServer(vcm);
		freerdp_peer_context_free(peer);
		freerdp_peer_free(peer);
	}).detach();
	return TRUE;
}

int main(int argc, char** argv)
{
	const std::string what = argc > 1 ? argv[1] : "";
	if (what == "png2dib" || what == "dib2png")
	{
		const std::string in { std::istreambuf_iterator<char>(std::cin), {} };
		std::cout << (what == "png2dib" ? oma::png_to_dib(in) : oma::dib_to_png(in));
		return 0;
	}
	if ((what == "windows" || what == "unix") && argc == 3)
	{
		std::string out;
		if (what == "windows")
			out = oma::windows_path(argv[2]);
		else if (!oma::unix_path(argv[2], out))
			out = "refused";
		std::cout << out;
		return 0;
	}
	if (what != "serve" || argc != 6)
		return 2;
	cert = argv[3], key = argv[4], folder = argv[5];
	winpr_InitializeSSL(WINPR_SSL_INIT_DEFAULT);
	WTSRegisterWtsApiFunctionTable(FreeRDP_InitWtsApi());
	freerdp_listener* listener = freerdp_listener_new();
	listener->PeerAccepted = accepted;
	if (!listener->Open(listener, "127.0.0.1", UINT16(atoi(argv[2]))))
		return 1;
	std::thread(commands).detach();
	say("listening");
	for (;;)
	{
		HANDLE events[32] = {};
		const DWORD n = listener->GetEventHandles(listener, events, 32);
		if (!n || WaitForMultipleObjects(n, events, FALSE, INFINITE) == WAIT_FAILED || !listener->CheckFileDescriptor(listener))
			return 1;
	}
}
