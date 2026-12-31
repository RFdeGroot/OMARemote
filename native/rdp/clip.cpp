#include "clip.hpp"

#include "../common/link.hpp"
#include "../gliff/clipboard.hpp"

#include <freerdp/channels/cliprdr.h>
#include <freerdp/utils/cliprdr_utils.h>
#include <winpr/shell.h>
#include <winpr/string.h>
#include <winpr/user.h>

#include <fcntl.h>
#include <png.h>
#include <spawn.h>
#include <sys/eventfd.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <cstring>
#include <deque>
#include <mutex>
#include <thread>

namespace oma
{

using gliff::ClipboardFile;

// The largest picture converted either way, and the most a single answer from the server may hold.
constexpr uint64_t kMaxPixels = 64ull * 1024 * 1024;
constexpr uint32_t kMaxAnswer = 256u * 1024 * 1024;
// The most of a file handed to the server per request; it asks for the rest.
constexpr uint32_t kMaxRange = 4u * 1024 * 1024;
constexpr uint64_t kAnswerMs = 30000; // an answer that never comes
constexpr uint64_t kListMs = 5000;    // the server's file list, before its offer goes on without files
constexpr const char* kText = "text/plain;charset=utf-8";
constexpr const char* kPng = "image/png";
// Ids of our own for the two registered formats (any above 0xC000 will do).
constexpr UINT32 kPngId = 0xC0F1, kFilesId = 0xC0F2;
constexpr const char* kPngName = "PNG";
constexpr const char* kFilesName = "FileGroupDescriptorW";

// ---------------------------------------------------------------- conversions

static uint32_t le32(const uint8_t* p) { return p[0] | p[1] << 8 | p[2] << 16 | uint32_t(p[3]) << 24; }
static uint32_t le16(const uint8_t* p) { return p[0] | uint32_t(p[1]) << 8; }
static void put32(std::string& s, uint32_t v)
{
	for (int i = 0; i < 4; i++)
		s += char(v >> (8 * i));
}

// A 24-bit bottom-up DIB, which everything on Windows reads. It has no transparency: white behind it.
std::string png_to_dib(const std::string& png)
{
	png_image image = {};
	image.version = PNG_IMAGE_VERSION;
	if (!png_image_begin_read_from_memory(&image, png.data(), png.size()))
		return {};
	std::string out;
	if (image.width && image.height && uint64_t(image.width) * image.height <= kMaxPixels)
	{
		image.format = PNG_FORMAT_BGR;
		const uint32_t stride = (image.width * 3 + 3) & ~3u;
		put32(out, 40);
		put32(out, image.width);
		put32(out, image.height);
		put32(out, 1 | 24 << 16); // planes, bits
		put32(out, 0);            // BI_RGB
		put32(out, stride * image.height);
		for (int i = 0; i < 4; i++)
			put32(out, 0);
		out.resize(40 + size_t(stride) * image.height);
		png_color white = { 255, 255, 255 };
		if (!png_image_finish_read(&image, &white, out.data() + 40, -png_int_32(stride), nullptr))
			out.clear();
	}
	png_image_free(&image);
	return out;
}

static uint8_t channel(uint32_t pixel, uint32_t mask)
{
	if (!mask)
		return 0;
	const int shift = __builtin_ctz(mask);
	const uint32_t max = mask >> shift;
	return uint8_t(uint64_t((pixel & mask) >> shift) * 255 / max);
}

std::string dib_to_png(const std::string& dib)
{
	const auto* p = reinterpret_cast<const uint8_t*>(dib.data());
	if (dib.size() < 40)
		return {};
	const uint32_t header = le32(p), bits = le16(p + 14), compression = le32(p + 16);
	const int32_t w = int32_t(le32(p + 4)), rawH = int32_t(le32(p + 8));
	if (header < 40 || header > 1024 || header > dib.size() || w <= 0 || rawH == 0 || rawH == INT32_MIN)
		return {};
	const uint32_t h = uint32_t(std::abs(rawH));
	if (uint64_t(w) * h > kMaxPixels || (compression != 0 && compression != 3) ||
	    (bits != 1 && bits != 4 && bits != 8 && bits != 16 && bits != 24 && bits != 32) ||
	    (compression == 3 && bits != 16 && bits != 32))
		return {};
	size_t at = header;
	uint32_t masks[3] = { 0xFF0000, 0xFF00, 0xFF };
	if (bits == 16)
		masks[0] = 0x7C00, masks[1] = 0x3E0, masks[2] = 0x1F;
	if (compression == 3)
	{
		if (dib.size() < 52)
			return {};
		for (int i = 0; i < 3; i++)
			masks[i] = le32(p + 40 + 4 * i); // in the header (52 bytes and up) or right after it
		if (header == 40)
			at += 12;
	}
	uint32_t colors = le32(p + 32);
	if (bits <= 8)
	{
		if (colors == 0 || colors > (1u << bits))
			colors = 1u << bits;
	}
	else if (colors > 256)
		return {};
	const size_t palette = at;
	at += size_t(colors) * 4;
	const size_t stride = (size_t(w) * bits + 31) / 32 * 4;
	if (at > dib.size() || dib.size() - at < stride * h)
		return {};
	std::string rgb(size_t(w) * h * 3, '\0');
	auto* o = reinterpret_cast<uint8_t*>(rgb.data());
	for (uint32_t y = 0; y < h; y++)
	{
		const uint8_t* row = p + at + stride * (rawH > 0 ? h - 1 - y : y);
		for (int32_t x = 0; x < w; x++, o += 3)
		{
			if (bits == 24)
				o[0] = row[x * 3 + 2], o[1] = row[x * 3 + 1], o[2] = row[x * 3];
			else if (bits > 8)
			{
				const uint32_t v = bits == 32 ? le32(row + size_t(x) * 4) : le16(row + size_t(x) * 2);
				for (int c = 0; c < 3; c++)
					o[c] = channel(v, masks[c]);
			}
			else
			{
				const size_t bit = size_t(x) * bits;
				const uint32_t i = (row[bit / 8] >> (8 - bits - bit % 8)) & ((1u << bits) - 1);
				if (i < colors)
				{
					const uint8_t* c = p + palette + size_t(i) * 4;
					o[0] = c[2], o[1] = c[1], o[2] = c[0];
				}
			}
		}
	}
	png_image image = {};
	image.version = PNG_IMAGE_VERSION;
	image.width = uint32_t(w);
	image.height = h;
	image.format = PNG_FORMAT_RGB;
	image.flags = PNG_IMAGE_FLAG_FAST;
	png_alloc_size_t size = PNG_IMAGE_PNG_SIZE_MAX(image);
	std::string out(size, '\0');
	if (!png_image_write_to_memory(&image, out.data(), &size, 0, rgb.data(), 0, nullptr))
		out.clear();
	else
		out.resize(size);
	png_image_free(&image);
	return out;
}

std::string windows_path(const std::string& path)
{
	std::string out = path;
	for (char& c : out)
		if (c == '/')
			c = '\\';
		else if (static_cast<unsigned char>(c) < 32 || strchr("\\:*?\"<>|", c))
			c = '_';
	return out;
}

bool unix_path(const std::string& path, std::string& out)
{
	out = path;
	std::replace(out.begin(), out.end(), '\\', '/');
	// A control character in a name would end up in a log line or a terminal.
	return gliff::safe_relative_path(out) &&
	       std::none_of(out.begin(), out.end(), [](char c) { return static_cast<unsigned char>(c) < 32 || c == 127; });
}

static std::string to_utf16(const std::string& text)
{
	size_t chars = 0;
	WCHAR* wide = ConvertUtf8NToWCharAlloc(text.data(), text.size(), &chars);
	if (!wide)
		return {};
	std::string out(reinterpret_cast<const char*>(wide), (chars + 1) * sizeof(WCHAR));
	free(wide);
	return out;
}

static std::string from_utf16(const char* data, size_t bytes)
{
	std::vector<WCHAR> wide(bytes / sizeof(WCHAR));
	if (wide.empty())
		return {};
	memcpy(wide.data(), data, wide.size() * sizeof(WCHAR));
	size_t len = 0;
	char* text = ConvertWCharNToUtf8Alloc(wide.data(), wide.size(), &len);
	if (!text)
		return {};
	std::string out(text, strnlen(text, len));
	free(text);
	return out;
}

// ---------------------------------------------------------------- the class

struct RdpClip::Impl
{
	std::function<void(const std::string&)> ui;
	const bool filesOut, filesIn;

	// ---- shared between the threads
	std::mutex lock; // the work and quit
	std::deque<std::function<void()>> work;
	bool quit = false;
	int wake = -1;
	std::mutex channel; // held while clip is used, so detach() can take it away
	CliprdrClientContext* clip = nullptr;
	std::thread thread;

	// ---- the clipboard's thread only
	gliff::Clipboard* local = nullptr;
	std::deque<std::function<void()>> later; // calls into local, never from inside one of its own
	bool ready = false;                      // the server said so: it can be told of formats
	bool serverFiles = false;                // the server takes and gives files

	// What this computer offers, and whether the server holds an offer of it.
	gliff::ClipOffer ours;
	bool told = false;
	uint32_t evenId = 2; // the server's transfer ids are even
	struct Answer        // our data for the request the server waits on
	{
		uint32_t id = 0;
		UINT32 format = 0;
		std::string data;
	};
	std::unique_ptr<Answer> answer;
	std::map<uint32_t, int> openFiles; // of ours, being read by the server
	uint32_t openSerial = 0;

	// What the server offers.
	uint32_t serial = 0;
	UINT32 textId = 0, pngId = 0, dibId = 0, filesId = 0;
	std::vector<ClipboardFile> files; // as offered on; lindex[i]: its place in the server's own list
	std::vector<uint32_t> lindex;
	std::string names; // text for a copy of files alone
	// The server's text, read at once: it stays pasteable while the link is down, and after the session.
	std::string kept;
	bool haveKept = false;
	std::vector<std::pair<uint32_t, size_t>> sizing; // stream id, index: sizes the list left out
	uint64_t listSince = 0;

	enum Kind { Text, Png, Dib, List };
	struct Wanted
	{
		uint32_t id = 0; // the transfer of local's it is for (List: none)
		Kind kind = Text;
		uint32_t serial = 0;
	};
	std::deque<Wanted> wanted; // data asked of the server, one at a time: answers carry no name
	bool waiting = false;      // the first of them has been asked
	uint64_t askedAt = 0;

	struct Outgoing // data being handed to local, in its chunks and at its pace
	{
		std::string data;
		size_t sent = 0;
		uint64_t acked = 0;
	};
	std::map<uint32_t, Outgoing> giving;

	struct Part
	{
		uint32_t stream = 0;
		uint32_t length = 0;
		std::string data;
	};
	struct Fetch // a file of the server's being read for local
	{
		uint32_t index = 0;
		uint64_t size = 0, asked = 0, given = 0, acked = 0;
		std::deque<Part> parts;
	};
	std::map<uint32_t, Fetch> fetches;
	uint32_t nextStream = 1;

	Impl(std::function<void(const std::string&)> u, bool out, bool in) : ui(std::move(u)), filesOut(out), filesIn(in) {}

	void post(std::function<void()> f)
	{
		{
			std::lock_guard<std::mutex> l(lock);
			work.push_back(std::move(f));
		}
		const uint64_t one = 1;
		(void)!write(wake, &one, sizeof one);
	}

	template <typename F> bool channelDo(F f)
	{
		std::lock_guard<std::mutex> l(channel);
		return clip && f(clip) == CHANNEL_RC_OK;
	}

	// ---- this computer's clipboard to the server

	bool haveText() const
	{
		return std::any_of(ours.mimes.begin(), ours.mimes.end(), [](const std::string& m) { return gliff::is_text_mime(m); });
	}
	bool havePng() const { return std::find(ours.mimes.begin(), ours.mimes.end(), kPng) != ours.mimes.end(); }
	bool haveFiles() const { return filesOut && serverFiles && !ours.files.empty(); }

	void tell(bool even)
	{
		if (!ready)
			return;
		std::vector<CLIPRDR_FORMAT> formats;
		if (haveFiles())
			formats.push_back({ kFilesId, const_cast<char*>(kFilesName) });
		if (havePng())
		{
			formats.push_back({ kPngId, const_cast<char*>(kPngName) });
			formats.push_back({ CF_DIB, nullptr });
		}
		if (haveText())
			formats.push_back({ CF_UNICODETEXT, nullptr });
		// An empty list empties the server's clipboard: only when what it holds is ours.
		if (formats.empty() && !told && !even)
			return;
		CLIPRDR_FORMAT_LIST list = {};
		list.common.msgType = CB_FORMAT_LIST;
		list.numFormats = UINT32(formats.size());
		list.formats = formats.data();
		told = channelDo([&](auto* c) { return c->ClientFormatList(c, &list); }) && !formats.empty();
	}

	void respond(const std::string& data)
	{
		CLIPRDR_FORMAT_DATA_RESPONSE r = {};
		r.common.msgType = CB_FORMAT_DATA_RESPONSE;
		r.common.msgFlags = data.empty() ? CB_RESPONSE_FAIL : CB_RESPONSE_OK;
		r.common.dataLen = UINT32(data.size());
		r.requestedFormatData = reinterpret_cast<const BYTE*>(data.data());
		channelDo([&](auto* c) { return c->ClientFormatDataResponse(c, &r); });
	}

	std::string fileList() const
	{
		std::vector<FILEDESCRIPTORW> all(ours.files.size());
		for (size_t i = 0; i < all.size(); i++)
		{
			const ClipboardFile& f = ours.files[i];
			FILEDESCRIPTORW& d = all[i];
			const std::string name = to_utf16(windows_path(f.path));
			if (name.empty() || name.size() > sizeof d.cFileName)
			{
				log("clipboard: a file's path is too long for Windows; the files are not sent");
				return {};
			}
			memcpy(d.cFileName, name.data(), name.size());
			d.dwFlags = FD_ATTRIBUTES | FD_FILESIZE | FD_PROGRESSUI;
			d.dwFileAttributes = f.dir ? FILE_ATTRIBUTE_DIRECTORY : FILE_ATTRIBUTE_NORMAL;
			d.nFileSizeHigh = DWORD(f.size >> 32);
			d.nFileSizeLow = DWORD(f.size);
		}
		BYTE* data = nullptr;
		UINT32 size = 0;
		std::string out;
		if (cliprdr_serialize_file_list_ex(CB_STREAM_FILECLIP_ENABLED, all.data(), UINT32(all.size()), &data, &size) == CHANNEL_RC_OK)
			out.assign(reinterpret_cast<char*>(data), size);
		free(data);
		return out;
	}

	void serverWantsData(UINT32 format)
	{
		answer.reset();
		if (format == kFilesId && haveFiles())
			return respond(fileList());
		const char* mime = format == CF_UNICODETEXT && haveText()               ? kText
		                   : (format == kPngId || format == CF_DIB) && havePng() ? kPng
		                                                                        : nullptr;
		if (!mime)
			return respond({});
		answer = std::make_unique<Answer>();
		answer->id = evenId;
		answer->format = format;
		evenId += 2;
		gliff::ClipRequest r;
		r.id = answer->id;
		r.serial = ours.serial;
		r.mime = mime;
		later.push_back([this, r] { local->onRequest(r); });
	}

	void closeFiles()
	{
		for (auto& [index, fd] : openFiles)
			close(fd);
		openFiles.clear();
	}

	void serverWantsFile(const CLIPRDR_FILE_CONTENTS_REQUEST& q)
	{
		std::string data;
		bool ok = false;
		if (haveFiles() && q.listIndex < ours.files.size() && !ours.files[q.listIndex].dir)
		{
			const uint64_t size = ours.files[q.listIndex].size;
			if (q.dwFlags & FILECONTENTS_SIZE)
			{
				put32(data, uint32_t(size));
				put32(data, uint32_t(size >> 32));
				ok = true;
			}
			else if (q.dwFlags & FILECONTENTS_RANGE)
			{
				if (openSerial != ours.serial)
					closeFiles();
				openSerial = ours.serial;
				auto it = openFiles.find(q.listIndex);
				if (it == openFiles.end())
				{
					if (openFiles.size() >= 8)
						closeFiles();
					it = openFiles.emplace(q.listIndex, local->openOffered(ours.serial, q.listIndex)).first;
				}
				const uint64_t at = uint64_t(q.nPositionHigh) << 32 | q.nPositionLow;
				if (it->second < 0)
					openFiles.erase(it);
				else
				{
					// Never more than was offered, though the file may have grown.
					data.resize(at < size ? size_t(std::min<uint64_t>({ q.cbRequested, kMaxRange, size - at })) : 0);
					size_t got = 0;
					ssize_t n = 1;
					while (got < data.size() && (n = pread(it->second, data.data() + got, data.size() - got, off_t(at + got))) > 0)
						got += size_t(n);
					ok = n >= 0 && got == data.size(); // it shrank: failed, not cut short
					if (at + got >= size)
					{
						close(it->second);
						openFiles.erase(it);
					}
				}
			}
		}
		CLIPRDR_FILE_CONTENTS_RESPONSE r = {};
		r.common.msgType = CB_FILECONTENTS_RESPONSE;
		r.common.msgFlags = ok ? CB_RESPONSE_OK : CB_RESPONSE_FAIL;
		r.streamId = q.streamId;
		r.cbRequested = ok ? UINT32(data.size()) : 0;
		r.requestedData = reinterpret_cast<const BYTE*>(data.data());
		channelDo([&](auto* c) { return c->ClientFileContentsResponse(c, &r); });
	}

	// ---- the server's clipboard to this computer

	void serverOffers(const std::vector<std::pair<UINT32, std::string>>& formats)
	{
		serial++;
		told = false; // it holds its own now
		answer.reset();
		textId = pngId = dibId = filesId = 0;
		files.clear();
		lindex.clear();
		names.clear();
		kept.clear();
		haveKept = false;
		sizing.clear();
		listSince = 0;
		fetches.clear();
		giving.clear();
		// The one already asked for is still answered; nobody waits for it now (its serial).
		wanted.resize(waiting ? 1 : 0);
		for (const auto& [id, name] : formats)
		{
			if (id == CF_UNICODETEXT)
				textId = id;
			else if (id == CF_DIB)
				dibId = id;
			else if (name == kPngName || name == kPng)
				pngId = id;
			else if (name == kFilesName)
				filesId = id;
		}
		if (filesId && filesIn && serverFiles)
		{
			// Names and sizes first: they are part of the offer. The contents wait for a paste.
			listSince = now_ms();
			wanted.push_back({ 0, List, serial });
			askNext();
		}
		else
			offerOn();
	}

	void offerOn()
	{
		listSince = 0;
		sizing.clear();
		gliff::ClipOffer o;
		o.serial = serial;
		if (textId || !files.empty())
			o.mimes.assign(std::begin(gliff::TEXT_MIMES), std::end(gliff::TEXT_MIMES));
		if (pngId || dibId)
			o.mimes.push_back(kPng);
		o.files = files;
		// Files alone get their names as text too, as file managers here give them: a clipboard
		// history that reads any text would otherwise settle for the file list, and fetch every file.
		if (!textId)
			for (const auto& f : files)
				if (f.path.find('/') == std::string::npos)
					names += (names.empty() ? "" : "\n") + f.path;
		later.push_back([this, o] { local->onOffer(o); });
		if (textId)
		{
			wanted.push_back({ 0, Text, serial });
			askNext();
		}
	}

	void askNext()
	{
		while (!waiting && !wanted.empty())
		{
			const Wanted& w = wanted.front();
			CLIPRDR_FORMAT_DATA_REQUEST r = {};
			r.common.msgType = CB_FORMAT_DATA_REQUEST;
			r.requestedFormatId = w.kind == Text ? textId : w.kind == Png ? pngId : w.kind == Dib ? dibId : filesId;
			askedAt = now_ms();
			waiting = w.serial == serial && channelDo([&](auto* c) { return c->ClientFormatDataRequest(c, &r); });
			if (!waiting)
				failWanted();
		}
	}

	void failWanted()
	{
		const Wanted w = wanted.front();
		wanted.pop_front();
		waiting = false;
		if (w.serial != serial)
			return;
		if (w.kind == List)
			offerOn();
		else
			abort(w.id);
	}

	void abort(uint32_t id)
	{
		later.push_back([this, id] { local->onAbort(id); });
	}

	void serverData(bool ok, const std::string& data)
	{
		if (!waiting || wanted.empty())
			return;
		if (!ok)
			failWanted();
		else
		{
			const Wanted w = wanted.front();
			wanted.pop_front();
			waiting = false;
			if (w.serial == serial)
			{
				if (w.kind == List)
					gotList(data);
				else if (w.kind == Text)
				{
					std::string text = from_utf16(data.data(), data.size());
					if (text.size() <= kMaxClipBytes)
					{
						kept = text;
						haveKept = true;
					}
					if (w.id)
						give(w.id, std::move(text));
				}
				else
				{
					const std::string png = w.kind == Png ? data : dib_to_png(data);
					if (png.empty())
					{
						log("clipboard: the server's image could not be read");
						abort(w.id);
					}
					else
						give(w.id, png);
				}
			}
		}
		askNext();
	}

	void gotList(const std::string& data)
	{
		FILEDESCRIPTORW* all = nullptr;
		UINT32 count = 0;
		const bool parsed = cliprdr_parse_file_list(reinterpret_cast<const BYTE*>(data.data()), UINT32(data.size()), &all, &count) == CHANNEL_RC_OK;
		if (!parsed || count > gliff::CLIP_MAX_ENTRIES)
			log("clipboard: the server's file list could not be used");
		for (UINT32 i = 0; parsed && count <= gliff::CLIP_MAX_ENTRIES && i < count; i++)
		{
			const FILEDESCRIPTORW& d = all[i];
			ClipboardFile f;
			if (!unix_path(from_utf16(reinterpret_cast<const char*>(d.cFileName), sizeof d.cFileName), f.path))
			{
				log("clipboard: the server's file list has an unsafe name; no files are taken");
				files.clear();
				sizing.clear();
				break;
			}
			f.dir = (d.dwFlags & FD_ATTRIBUTES) && (d.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY);
			if (!f.dir && (d.dwFlags & FD_FILESIZE))
				f.size = uint64_t(d.nFileSizeHigh) << 32 | d.nFileSizeLow;
			else if (!f.dir)
				sizing.push_back({ nextStream++, files.size() });
			files.push_back(f);
			lindex.push_back(i);
		}
		free(all);
		if (sizing.empty())
			return offerOn();
		for (const auto& [stream, index] : std::vector(sizing))
			if (!askFile(stream, lindex[index], FILECONTENTS_SIZE, 0, 8))
			{
				files.clear();
				return offerOn();
			}
	}

	bool askFile(uint32_t stream, uint32_t index, uint32_t flags, uint64_t at, uint32_t length)
	{
		CLIPRDR_FILE_CONTENTS_REQUEST r = {};
		r.common.msgType = CB_FILECONTENTS_REQUEST;
		r.streamId = stream;
		r.listIndex = index;
		r.dwFlags = flags;
		r.nPositionLow = UINT32(at);
		r.nPositionHigh = UINT32(at >> 32);
		r.cbRequested = length;
		return channelDo([&](auto* c) { return c->ClientFileContentsRequest(c, &r); });
	}

	// Asks for more of a file while no more than CLIP_WINDOW chunks are on their way or unwritten.
	void fetchMore(uint32_t id)
	{
		Fetch& f = fetches.at(id);
		while (f.asked < f.size && f.asked - f.acked < gliff::CLIP_WINDOW * gliff::CLIP_CHUNK)
		{
			Part p;
			p.stream = nextStream++;
			p.length = uint32_t(std::min<uint64_t>(gliff::CLIP_CHUNK, f.size - f.asked));
			if (!askFile(p.stream, f.index, FILECONTENTS_RANGE, f.asked, p.length))
			{
				fetches.erase(id);
				abort(id);
				return;
			}
			f.asked += p.length;
			f.parts.push_back(std::move(p));
		}
	}

	void toLocal(uint32_t id, uint64_t at, std::string chunk, bool done)
	{
		gliff::ClipData d;
		d.id = id;
		d.offset = at;
		d.len = uint32_t(chunk.size());
		d.done = done;
		later.push_back([this, d, chunk = std::move(chunk)] { local->onData(d, reinterpret_cast<const uint8_t*>(chunk.data())); });
	}

	void serverFile(bool ok, uint32_t stream, const std::string& data)
	{
		for (auto it = sizing.begin(); it != sizing.end(); ++it)
			if (it->first == stream)
			{
				if (ok && data.size() >= 8)
				{
					const auto* p = reinterpret_cast<const uint8_t*>(data.data());
					files[it->second].size = uint64_t(le32(p + 4)) << 32 | le32(p);
					sizing.erase(it);
				}
				else
				{
					log("clipboard: the server did not say how large a file is; no files are taken");
					files.clear();
					sizing.clear();
				}
				if (sizing.empty())
					offerOn();
				return;
			}
		for (auto& [id, f] : fetches)
			for (size_t i = 0; i < f.parts.size(); i++)
			{
				Part& p = f.parts[i];
				if (p.stream != stream)
					continue;
				if (!ok || data.empty() || data.size() > p.length - p.data.size())
				{
					const uint32_t failed = id;
					fetches.erase(id);
					abort(failed);
					return;
				}
				p.data += data;
				if (p.data.size() < p.length)
				{
					// Less than asked for: the rest of this part again.
					uint64_t at = f.given + p.data.size();
					for (size_t j = 0; j < i; j++)
						at += f.parts[j].length;
					p.stream = nextStream++;
					if (!askFile(p.stream, f.index, FILECONTENTS_RANGE, at, uint32_t(p.length - p.data.size())))
					{
						const uint32_t failed = id;
						fetches.erase(id);
						abort(failed);
					}
					return;
				}
				while (!f.parts.empty() && f.parts.front().data.size() == f.parts.front().length)
				{
					std::string chunk = std::move(f.parts.front().data);
					f.parts.pop_front();
					const uint64_t at = f.given;
					f.given += chunk.size();
					toLocal(id, at, std::move(chunk), f.given == f.size);
				}
				if (f.given == f.size)
					fetches.erase(id);
				return;
			}
	}

	void give(uint32_t id, std::string data)
	{
		giving[id].data = std::move(data);
		giveMore(id);
	}

	void giveMore(uint32_t id)
	{
		Outgoing& o = giving.at(id);
		bool done = false;
		while (!done && o.sent - o.acked < gliff::CLIP_WINDOW * gliff::CLIP_CHUNK)
		{
			const size_t n = std::min(gliff::CLIP_CHUNK, o.data.size() - o.sent);
			done = o.sent + n == o.data.size();
			toLocal(id, o.sent, o.data.substr(o.sent, n), done);
			o.sent += n;
		}
		if (done)
			giving.erase(id);
	}

	// ---- what Gliff's clipboard says to "its server"

	void fromLocal(const std::string& body, const std::string& payload)
	{
		cbor::Reader r(body.data(), body.size());
		int64_t n = 0;
		switch (gliff::open(r, n))
		{
			case 8:
			{
				gliff::ClipOffer o;
				if (!gliff::decode(r, n, o))
				{
					// More types than Gliff's own limit allows: nothing of it is offered.
					o = {};
				}
				ours = o;
				closeFiles();
				tell(false);
				break;
			}
			case 9:
			{
				gliff::ClipRequest q;
				if (gliff::decode(r, n, q))
					localWants(q);
				break;
			}
			case 10:
			{
				gliff::ClipData d;
				if (!gliff::decode(r, n, d) || !answer || d.id != answer->id)
					break;
				answer->data += payload;
				const uint64_t got = answer->data.size();
				if (!d.done)
				{
					const uint32_t id = d.id;
					later.push_back([this, id, got] { local->onAck(id, got); });
					break;
				}
				const auto a = std::move(answer);
				respond(a->format == CF_UNICODETEXT ? to_utf16(a->data) : a->format == CF_DIB ? png_to_dib(a->data) : a->data);
				break;
			}
			case 13:
			case 14:
			{
				uint32_t id = 0;
				uint64_t got = 0;
				if (!gliff::decodeIdAndCount(r, n, id, got))
					break;
				if (auto f = fetches.find(id); f != fetches.end())
				{
					f->second.acked = got;
					if (got)
						fetchMore(id);
					else
						fetches.erase(f); // an abort has no count
				}
				else if (auto g = giving.find(id); g != giving.end())
				{
					g->second.acked = got;
					if (got)
						giveMore(id);
					else
						giving.erase(g);
				}
				else if (answer && answer->id == id)
				{
					answer.reset();
					respond({});
				}
				// Asked of the server but not wanted any more: its answer goes nowhere.
				for (size_t i = 0; !got && i < wanted.size(); i++)
					if (wanted[i].id == id && wanted[i].kind != List)
						wanted[i].serial = 0;
				break;
			}
			default: break;
		}
	}

	void localWants(const gliff::ClipRequest& q)
	{
		if (q.serial != serial)
			return abort(q.id);
		if (q.isFile)
		{
			if (q.file >= files.size() || files[size_t(q.file)].dir)
				return abort(q.id);
			if (files[size_t(q.file)].size == 0)
				return toLocal(q.id, 0, {}, true);
			Fetch f;
			f.index = lindex[size_t(q.file)];
			f.size = files[size_t(q.file)].size;
			fetches[q.id] = std::move(f);
			return fetchMore(q.id);
		}
		if (gliff::is_text_mime(q.mime) && haveKept)
			return give(q.id, kept);
		if (gliff::is_text_mime(q.mime) && textId)
			wanted.push_back({ q.id, Text, serial });
		else if (gliff::is_text_mime(q.mime) && !names.empty())
			return give(q.id, names);
		else if (q.mime == kPng && (pngId || dibId))
			wanted.push_back({ q.id, pngId ? Png : Dib, serial });
		else
			return abort(q.id);
		askNext();
	}

	// ---- the channel

	// Up or gone: what was asked of the channel before is never answered now. The server's offer
	// stays (its text can still be pasted), until the server makes another.
	void channelChanged()
	{
		ready = false;
		told = false;
		answer.reset();
		for (const Wanted& w : wanted)
			if (w.id)
				abort(w.id);
		for (const auto& f : fetches)
			abort(f.first);
		if (listSince)
		{
			files.clear();
			offerOn();
		}
		wanted.clear();
		waiting = false;
		fetches.clear();
	}

	// The session ends while the clipboard here is the server's: its text stays, in wl-copy's hands.
	void leaveText()
	{
		int in[2];
		if (pipe2(in, O_CLOEXEC) != 0)
			return;
		posix_spawn_file_actions_t files;
		posix_spawn_file_actions_init(&files);
		posix_spawn_file_actions_adddup2(&files, in[0], 0);
		posix_spawn_file_actions_addopen(&files, 1, "/dev/null", O_WRONLY, 0);
		posix_spawn_file_actions_addopen(&files, 2, "/dev/null", O_WRONLY, 0);
		posix_spawn_file_actions_addclosefrom_np(&files, 3);
		char* const argv[] = { const_cast<char*>("wl-copy"), nullptr };
		pid_t pid = -1;
		const bool started = posix_spawnp(&pid, "wl-copy", &files, nullptr, argv, environ) == 0;
		posix_spawn_file_actions_destroy(&files);
		close(in[0]);
		for (size_t at = 0; started && at < kept.size();)
		{
			const ssize_t n = write(in[1], kept.data() + at, kept.size() - at);
			if (n <= 0)
				break;
			at += size_t(n);
		}
		close(in[1]);
		if (started)
			waitpid(pid, nullptr, 0); // it goes on in the background
	}

	void monitorReady(uint32_t flags)
	{
		serverFiles = flags & CB_STREAM_FILECLIP_ENABLED;
		CLIPRDR_GENERAL_CAPABILITY_SET general = {};
		general.capabilitySetType = CB_CAPSTYPE_GENERAL;
		general.capabilitySetLength = CB_CAPSTYPE_GENERAL_LEN;
		general.version = CB_CAPS_VERSION_2;
		general.generalFlags = CB_USE_LONG_FORMAT_NAMES;
		if (filesOut || filesIn)
			general.generalFlags |= CB_STREAM_FILECLIP_ENABLED | CB_FILECLIP_NO_FILE_PATHS;
		CLIPRDR_CAPABILITIES caps = {};
		caps.cCapabilitiesSets = 1;
		caps.capabilitySets = reinterpret_cast<CLIPRDR_CAPABILITY_SET*>(&general);
		ready = channelDo([&](auto* c) { return c->ClientCapabilities(c, &caps); });
		log("clipboard: shared with the server: text, images%s", (filesOut || filesIn) ? serverFiles ? ", files" : "; the server takes no files" : "");
		tell(true); // the server waits for a list, an empty one too
	}

	void tick()
	{
		const uint64_t now = now_ms();
		if (waiting && now - askedAt > kAnswerMs)
		{
			log("clipboard: the server did not answer");
			failWanted();
			askNext();
		}
		if (listSince && now - listSince > kListMs)
		{
			log("clipboard: the server's file list took too long: taken without files");
			files.clear();
			for (auto& w : wanted)
				if (w.kind == List)
					w.serial = 0;
			offerOn();
		}
	}

	void run()
	{
		gliff::Seat seat;
		seat.start();
		{
			// Offered from the start, as Windows' own client does: "copied before connecting" counts.
			gliff::Clipboard clipboard(seat, [this](const std::string& b, const std::string& p) { fromLocal(b, p); }, ui,
			                           gliff::ClipHandover{ 1, false });
			local = &clipboard;
			clipboard.setSharePasswords(true); // as before: RDP has no switch for them (README)
			clipboard.setEnabled(true);
			if (!clipboard.enabled())
				log("no clipboard access here (ext-data-control): the clipboard is not shared");
			// Gliff leaves the server's first offer where it is. Here an empty one takes that place.
			clipboard.onOffer({});
			// A copy there and one here at the same moment: there it already took the place of ours.
			clipboard.setServerDropsCrossed(true);
			for (;;)
			{
				std::deque<std::function<void()>> todo;
				{
					std::lock_guard<std::mutex> l(lock);
					if (quit)
						break;
					todo.swap(work);
				}
				for (auto& f : todo)
					f();
				while (!later.empty())
				{
					const auto f = std::move(later.front());
					later.pop_front();
					f();
				}
				seat.flush();
				std::vector<pollfd> fds = { { wake, POLLIN, 0 }, { seat.fd(), POLLIN, 0 } };
				clipboard.addFds(fds);
				if (poll(fds.data(), fds.size(), 250) < 0 && errno != EINTR)
					break;
				if (fds[0].revents)
				{
					uint64_t count;
					(void)!read(wake, &count, sizeof count);
				}
				if (fds[1].revents & (POLLIN | POLLHUP | POLLERR))
					seat.dispatch();
				clipboard.handleFds(std::vector<pollfd>(fds.begin() + 2, fds.end()));
				clipboard.tick();
				tick();
			}
			closeFiles();
			later.clear();
			if (haveKept && !kept.empty() && seat.ownsSelection())
				leaveText();
		}
		local = nullptr;
	}

	// ---- FreeRDP's callbacks, on its channel thread: copied, and handed over

	static Impl* of(CliprdrClientContext* c) { return static_cast<Impl*>(c->custom); }
	uint32_t capsFlags = 0; // the channel thread's own

	static UINT onCaps(CliprdrClientContext* c, const CLIPRDR_CAPABILITIES* caps)
	{
		const auto* set = reinterpret_cast<const CLIPRDR_GENERAL_CAPABILITY_SET*>(caps->capabilitySets);
		if (caps->cCapabilitiesSets && set->capabilitySetType == CB_CAPSTYPE_GENERAL)
			of(c)->capsFlags = set->generalFlags;
		return CHANNEL_RC_OK;
	}

	static UINT onReady(CliprdrClientContext* c, const CLIPRDR_MONITOR_READY*)
	{
		Impl* i = of(c);
		i->post([i, flags = i->capsFlags] { i->monitorReady(flags); });
		return CHANNEL_RC_OK;
	}

	static UINT onFormats(CliprdrClientContext* c, const CLIPRDR_FORMAT_LIST* list)
	{
		CLIPRDR_FORMAT_LIST_RESPONSE r = {};
		r.common.msgType = CB_FORMAT_LIST_RESPONSE;
		r.common.msgFlags = CB_RESPONSE_OK;
		const UINT rc = c->ClientFormatListResponse(c, &r);
		std::vector<std::pair<UINT32, std::string>> formats;
		for (UINT32 i = 0; i < list->numFormats; i++)
			formats.push_back({ list->formats[i].formatId, list->formats[i].formatName ? list->formats[i].formatName : "" });
		Impl* i = of(c);
		i->post([i, formats] { i->serverOffers(formats); });
		return rc;
	}

	static UINT onFormatsTaken(CliprdrClientContext*, const CLIPRDR_FORMAT_LIST_RESPONSE*) { return CHANNEL_RC_OK; }

	static UINT onDataRequest(CliprdrClientContext* c, const CLIPRDR_FORMAT_DATA_REQUEST* q)
	{
		Impl* i = of(c);
		i->post([i, format = q->requestedFormatId] { i->serverWantsData(format); });
		return CHANNEL_RC_OK;
	}

	static UINT onData(CliprdrClientContext* c, const CLIPRDR_FORMAT_DATA_RESPONSE* r)
	{
		Impl* i = of(c);
		const bool ok = (r->common.msgFlags & CB_RESPONSE_OK) && r->requestedFormatData && r->common.dataLen <= kMaxAnswer;
		std::string data;
		if (ok)
			data.assign(reinterpret_cast<const char*>(r->requestedFormatData), r->common.dataLen);
		i->post([i, ok, data = std::move(data)] { i->serverData(ok, data); });
		return CHANNEL_RC_OK;
	}

	static UINT onFileRequest(CliprdrClientContext* c, const CLIPRDR_FILE_CONTENTS_REQUEST* q)
	{
		Impl* i = of(c);
		i->post([i, q = *q] { i->serverWantsFile(q); });
		return CHANNEL_RC_OK;
	}

	static UINT onFile(CliprdrClientContext* c, const CLIPRDR_FILE_CONTENTS_RESPONSE* r)
	{
		Impl* i = of(c);
		const bool ok = (r->common.msgFlags & CB_RESPONSE_OK) && r->requestedData && r->cbRequested <= gliff::CLIP_CHUNK;
		std::string data;
		if (ok)
			data.assign(reinterpret_cast<const char*>(r->requestedData), r->cbRequested);
		i->post([i, ok, stream = r->streamId, data = std::move(data)] { i->serverFile(ok, stream, data); });
		return CHANNEL_RC_OK;
	}
};

RdpClip::RdpClip(std::function<void(const std::string&)> ui, bool filesOut, bool filesIn)
    : m(std::make_unique<Impl>(std::move(ui), filesOut, filesIn))
{
	m->wake = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
	m->thread = std::thread([this] { m->run(); });
}

RdpClip::~RdpClip()
{
	detach();
	{
		std::lock_guard<std::mutex> l(m->lock);
		m->quit = true;
	}
	m->post([] {});
	m->thread.join();
	close(m->wake);
}

void RdpClip::attach(CliprdrClientContext* clip)
{
	clip->custom = m.get();
	clip->ServerCapabilities = Impl::onCaps;
	clip->MonitorReady = Impl::onReady;
	clip->ServerFormatList = Impl::onFormats;
	clip->ServerFormatListResponse = Impl::onFormatsTaken;
	clip->ServerFormatDataRequest = Impl::onDataRequest;
	clip->ServerFormatDataResponse = Impl::onData;
	clip->ServerFileContentsRequest = Impl::onFileRequest;
	clip->ServerFileContentsResponse = Impl::onFile;
	{
		std::lock_guard<std::mutex> l(m->channel);
		m->clip = clip;
	}
	m->post([i = m.get()] { i->channelChanged(); });
}

void RdpClip::detach()
{
	{
		std::lock_guard<std::mutex> l(m->channel);
		m->clip = nullptr;
	}
	m->post([i = m.get()] { i->channelChanged(); });
}

void RdpClip::setFocused(bool focused)
{
	m->post([i = m.get(), focused] { i->local->setFocused(focused); });
}

void RdpClip::cancel(uint32_t job)
{
	m->post([i = m.get(), job] { i->local->cancel(job); });
}

} // namespace oma
