#pragma once

// The clipboard of an RDP session: text, images and (when the connection allows it) files.
//
// This side of it is Gliff's (../gliff/clipboard.hpp, ../gliff/seat.hpp): offers without the data,
// shared while the view has the focus, files through a private spool folder. This class stands where
// Gliff's server would, and says the same to Windows in RDP's clipboard channel (MS-RDPECLIP).
//
// All of it runs on a thread of its own, so a large image never holds up the picture. FreeRDP's
// callbacks (its channel thread) and the main thread only hand it work.

#include <freerdp/client/cliprdr.h>

#include <functional>
#include <memory>
#include <string>

namespace oma
{

class RdpClip
{
  public:
	// ui: a line for the UI (called from the clipboard's thread). filesOut, filesIn: whether files go
	// to the server, and come from it.
	RdpClip(std::function<void(const std::string&)> ui, bool filesOut, bool filesIn);
	~RdpClip(); // ends the thread; its spool folders go

	void attach(CliprdrClientContext* clip); // the channel is up
	void detach();                           // and gone: clip is not used after this returns
	void setFocused(bool focused);
	void cancel(uint32_t job); // a slow paste's cancel button

  private:
	struct Impl;
	std::unique_ptr<Impl> m;
};

// ---- conversions, apart for the tests. Empty when the data is not what it should be.
std::string png_to_dib(const std::string& png);
std::string dib_to_png(const std::string& dib);
std::string windows_path(const std::string& path); // '/' to '\', and what Windows refuses in names to '_'
bool unix_path(const std::string& path, std::string& out); // '\' to '/'; false when unsafe

} // namespace oma
