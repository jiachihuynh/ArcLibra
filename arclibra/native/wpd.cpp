// Kindle over MTP for arclibra/kindle.py, on Windows Portable Devices. Every call blocks and stands alone.
// Results: >= 0 fine, -1 error, -2 no documents folder (locked), -3 cancelled.
#include <initguid.h>
#include <windows.h>
#include <propidl.h>
#include <portabledeviceapi.h>
#include <portabledevicetypes.h>
#include <portabledevice.h>
#include <string>
#include <vector>

typedef void (*NameFn)(const wchar_t *);
typedef int (*StepFn)(long long done, long long total);        // non-zero cancels

template <class T> struct Ref {
    T *p = nullptr;
    ~Ref() { if (p) p->Release(); }
    T *operator->() { return p; }
    T **operator&() { return &p; }
};
struct Com {
    HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    ~Com() { if (SUCCEEDED(hr)) CoUninitialize(); }
};

struct Kindle {
    Ref<IPortableDevice> device;
    Ref<IPortableDeviceContent> content;
    Ref<IPortableDeviceProperties> props;
    std::wstring storage, documents;

    bool open(const wchar_t *id) {
        Ref<IPortableDeviceValues> client;
        if (FAILED(CoCreateInstance(CLSID_PortableDeviceValues, nullptr, CLSCTX_INPROC_SERVER, IID_IPortableDeviceValues, (void **)&client)))
            return false;
        client->SetStringValue(WPD_CLIENT_NAME, L"ArcLibra");
        client->SetUnsignedIntegerValue(WPD_CLIENT_MAJOR_VERSION, 1);
        client->SetUnsignedIntegerValue(WPD_CLIENT_SECURITY_QUALITY_OF_SERVICE, SECURITY_IMPERSONATION);
        return SUCCEEDED(CoCreateInstance(CLSID_PortableDeviceFTM, nullptr, CLSCTX_INPROC_SERVER, IID_IPortableDevice, (void **)&device))
            && SUCCEEDED(device->Open(id, client.p)) && SUCCEEDED(device->Content(&content))
            && SUCCEEDED(content->Properties(&props));
    }
    ~Kindle() { if (device.p) device->Close(); }

    bool children(const std::wstring &parent, std::vector<std::wstring> &out) {
        Ref<IEnumPortableDeviceObjectIDs> list;
        if (FAILED(content->EnumObjects(0, parent.c_str(), nullptr, &list))) return false;
        for (;;) {
            LPWSTR ids[32]; DWORD n = 0;
            HRESULT hr = list->Next(32, ids, &n);
            for (DWORD i = 0; i < n; i++) { out.push_back(ids[i]); CoTaskMemFree(ids[i]); }
            if (hr != S_OK) return SUCCEEDED(hr);
        }
    }
    std::wstring name(const std::wstring &id, bool &folder) {
        Ref<IPortableDeviceValues> v;
        std::wstring out;
        folder = false;
        if (FAILED(props->GetValues(id.c_str(), nullptr, &v))) return out;
        GUID type;
        if (SUCCEEDED(v->GetGuidValue(WPD_OBJECT_CONTENT_TYPE, &type)))
            folder = IsEqualGUID(type, WPD_CONTENT_TYPE_FOLDER) || IsEqualGUID(type, WPD_CONTENT_TYPE_FUNCTIONAL_OBJECT);
        LPWSTR s = nullptr;
        if (FAILED(v->GetStringValue(WPD_OBJECT_ORIGINAL_FILE_NAME, &s)) || !s || !*s) {
            CoTaskMemFree(s); s = nullptr;
            v->GetStringValue(WPD_OBJECT_NAME, &s);
        }
        if (s) { out = s; CoTaskMemFree(s); }
        return out;
    }
    // Object id of a folder such as L"documents" or L"system/thumbnails", empty when there is none.
    bool locate(std::wstring path = L"documents") {
        std::vector<std::wstring> stores;
        if (!children(WPD_DEVICE_OBJECT_ID, stores)) return false;
        for (auto &store : stores) {
            std::wstring at = store;
            for (size_t from = 0; !at.empty() && from <= path.size();) {
                size_t to = path.find(L'/', from);
                if (to == std::wstring::npos) to = path.size();
                std::wstring part = path.substr(from, to - from), next;
                std::vector<std::wstring> ids;
                children(at, ids);
                for (auto &id : ids) {
                    bool folder;
                    if (!_wcsicmp(name(id, folder).c_str(), part.c_str()) && folder) { next = id; break; }
                }
                at = next;
                from = to + 1;
            }
            if (!at.empty()) { storage = store; documents = at; return true; }
        }
        return false;
    }
};

#define API extern "C" __declspec(dllexport)

// "id \t name maker" for every portable device
API int wpd_devices(NameFn found) {
    Com com;
    Ref<IPortableDeviceManager> manager;
    if (FAILED(CoCreateInstance(CLSID_PortableDeviceManager, nullptr, CLSCTX_INPROC_SERVER, IID_IPortableDeviceManager, (void **)&manager)))
        return -1;
    manager->RefreshDeviceList();
    DWORD n = 0;
    if (FAILED(manager->GetDevices(nullptr, &n))) return -1;
    if (!n) return 0;
    std::vector<LPWSTR> ids(n);
    if (FAILED(manager->GetDevices(ids.data(), &n))) return -1;
    for (DWORD i = 0; i < n && i < ids.size(); i++) {
        wchar_t text[256];
        DWORD size = 256;
        std::wstring line = std::wstring(ids[i]) + L"\t";
        if (SUCCEEDED(manager->GetDeviceFriendlyName(ids[i], text, &size))) line += text;
        else if (size = 256, SUCCEEDED(manager->GetDeviceDescription(ids[i], text, &size))) line += text;
        found(line.c_str());
        CoTaskMemFree(ids[i]);
    }
    return (int)n;
}

API int wpd_ready(const wchar_t *id) {
    Com com;
    Kindle k;
    return !k.open(id) ? -1 : k.locate() ? 1 : -2;
}

API long long wpd_free(const wchar_t *id) {
    Com com;
    Kindle k;
    if (!k.open(id) || !k.locate()) return -1;
    Ref<IPortableDeviceValues> v;
    ULONGLONG n = 0;
    if (FAILED(k.props->GetValues(k.storage.c_str(), nullptr, &v))
        || FAILED(v->GetUnsignedLargeIntegerValue(WPD_STORAGE_FREE_SPACE_IN_BYTES, &n))) return -1;
    return (long long)n;
}

API int wpd_list(const wchar_t *id, NameFn found) {
    Com com;
    Kindle k;
    if (!k.open(id)) return -1;
    if (!k.locate()) return -2;
    std::vector<std::wstring> todo{k.documents};
    int count = 0;
    while (!todo.empty()) {
        std::wstring at = todo.back();
        todo.pop_back();
        std::vector<std::wstring> ids;
        if (!k.children(at, ids)) return -1;
        for (auto &child : ids) {
            bool folder;
            std::wstring name = k.name(child, folder);
            if (name.empty() || name[0] == L'.') continue;
            if (!folder) { found(name.c_str()); count++; }
            else if (_wcsicmp(name.c_str(), L"dictionaries")
                     && (name.size() < 4 || _wcsicmp(name.c_str() + name.size() - 4, L".sdr"))) todo.push_back(child);
        }
    }
    return count;
}

API int wpd_send(const wchar_t *id, const wchar_t *folder_path, const wchar_t *path, const wchar_t *name, StepFn step) {
    Com com;
    Kindle k;
    if (!k.open(id)) return -1;
    if (!k.locate(folder_path)) return -2;
    std::vector<std::wstring> ids;
    if (!k.children(k.documents, ids)) return -1;
    for (auto &child : ids) {
        bool folder;
        if (!_wcsicmp(k.name(child, folder).c_str(), name)) return 0;     // already there: leave it alone
    }
    HANDLE file = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, nullptr);
    if (file == INVALID_HANDLE_VALUE) return -1;
    struct Closer { HANDLE h; ~Closer() { CloseHandle(h); } } closer{file};
    LARGE_INTEGER total;
    Ref<IPortableDeviceValues> v;
    if (!GetFileSizeEx(file, &total)
        || FAILED(CoCreateInstance(CLSID_PortableDeviceValues, nullptr, CLSCTX_INPROC_SERVER, IID_IPortableDeviceValues, (void **)&v)))
        return -1;
    v->SetStringValue(WPD_OBJECT_PARENT_ID, k.documents.c_str());
    v->SetStringValue(WPD_OBJECT_NAME, name);
    v->SetStringValue(WPD_OBJECT_ORIGINAL_FILE_NAME, name);
    v->SetUnsignedLargeIntegerValue(WPD_OBJECT_SIZE, (ULONGLONG)total.QuadPart);
    v->SetGuidValue(WPD_OBJECT_FORMAT, WPD_OBJECT_FORMAT_UNSPECIFIED);
    v->SetGuidValue(WPD_OBJECT_CONTENT_TYPE, WPD_CONTENT_TYPE_GENERIC_FILE);
    Ref<IStream> stream;
    DWORD chunk = 0;
    if (FAILED(k.content->CreateObjectWithPropertiesAndData(v.p, &stream, &chunk, nullptr))) return -1;
    std::vector<char> buffer(chunk < 65536 ? 262144 : chunk);
    long long done = 0;
    int result = 0;
    while (done < total.QuadPart) {
        DWORD got = 0;
        if (!ReadFile(file, buffer.data(), (DWORD)buffer.size(), &got, nullptr) || !got) { result = -1; break; }
        for (DWORD at = 0; at < got;) {
            ULONG wrote = 0;
            if (FAILED(stream->Write(buffer.data() + at, got - at, &wrote)) || !wrote) { result = -1; break; }
            at += wrote;
        }
        if (result) break;
        done += got;
        if (step(done, total.QuadPart)) { result = -3; break; }
    }
    if (!result && FAILED(stream->Commit(STGC_DEFAULT))) result = -1;
    if (result) {
        Ref<IPortableDeviceDataStream> data;                               // without a commit nothing is kept
        if (SUCCEEDED(stream->QueryInterface(IID_IPortableDeviceDataStream, (void **)&data))) data->Cancel();
        stream->Revert();
    }
    return result;
}
