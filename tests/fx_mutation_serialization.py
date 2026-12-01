"""Compile the produced FX lock and cosave paths against VM and SKSE stand-ins."""
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = (root / "src/Papyrus/sslLibrary/sslActorLibrary.cpp").read_text(encoding="utf-8")
block = source[source.index("    namespace\n    {"):source.index("    int32_t ValidateActorImpl(")]
code = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <unordered_map>
#include <unordered_set>
#include <vector>
namespace logger { template<class... T> void warn(const char*, T...) {} void error(const char*) {} }
namespace RE {
using FormID = uint32_t;
struct StaticFunctionTag {};
struct Actor {
    uint32_t id;
    uint32_t GetFormID() const { return id; }
};
namespace BSScript {
struct Stack {};
struct IVirtualMachine {};
namespace Internal {
struct VirtualMachine : IVirtualMachine {
    std::unordered_set<uint32_t> running;
    Stack stack;
    bool GetStackByID(uint32_t id, Stack** out) {
        if (!running.contains(id))
            return false;
        *out = &stack;
        return true;
    }
};
}
}
}
using VM = RE::BSScript::IVirtualMachine;
using StackID = uint32_t;
namespace SKSE {
struct SerializationInterface {
    std::vector<uint32_t> values;
    size_t offset = 0;
    template<class T> bool WriteRecordData(T value) {
        values.push_back(value);
        return true;
    }
    template<class T> uint32_t ReadRecordData(T& value) {
        if (offset >= values.size())
            return 0;
        value = values[offset++];
        return sizeof(T);
    }
    bool ResolveFormID(uint32_t oldID, uint32_t& newID) {
        if (oldID == 19)
            return false;
        newID = oldID + 100;
        return true;
    }
};
}
""" + block + r"""
int main() {
    using VMachine = RE::BSScript::Internal::VirtualMachine;
    VMachine vm;
    RE::Actor a{17}, unresolved{19}, remapped{117};
    vm.running = {11, 12, 13, 14};
    auto old = TryBeginFxMutation(&vm, 11, nullptr, &a);
    auto other = TryBeginFxMutation(&vm, 13, nullptr, &unresolved);
    assert(old && other > old && !TryBeginFxMutation(&vm, 12, nullptr, &a));

    SKSE::SerializationInterface record;
    SaveFxMutations(&record);
    const auto len = static_cast<uint32_t>(record.values.size() * sizeof(uint32_t));
    assert(len == 28);
    ClearFxMutations();
    LoadFxMutations(&record, len);
    // A suspended old frame still owns the lock after loading and actor ID remapping.
    assert(!TryBeginFxMutation(&vm, 12, nullptr, &remapped));
    EndFxMutation(nullptr, &remapped, old);
    auto fresh = TryBeginFxMutation(&vm, 12, nullptr, &remapped);
    assert(fresh > other);

    // A cancelled frame need not reach End. Its stale release cannot release a newer owner.
    vm.running.erase(12);
    auto next = TryBeginFxMutation(&vm, 14, nullptr, &remapped);
    assert(next > fresh);
    EndFxMutation(nullptr, &remapped, fresh);
    assert(!TryBeginFxMutation(&vm, 11, nullptr, &remapped));

    // Bad length and short reads leave the running lease map untouched.
    record.offset = 0;
    LoadFxMutations(&record, len - 1);
    assert(!TryBeginFxMutation(&vm, 11, nullptr, &remapped));
    record.offset = 0;
    record.values.pop_back();
    LoadFxMutations(&record, len);
    assert(!TryBeginFxMutation(&vm, 11, nullptr, &remapped));

    EndFxMutation(nullptr, nullptr, next);
    assert(TryBeginFxMutation(&vm, 11, nullptr, &remapped));
}
"""
with tempfile.TemporaryDirectory(prefix="pplus-fx-cosave-") as tmp:
    src = Path(tmp) / "fx_cosave.cpp"
    src.write_text(code, encoding="utf-8")
    subprocess.run(["cl", "/nologo", "/EHsc", "/std:c++latest", str(src)], cwd=tmp, check=True)
    subprocess.run([str(src.with_suffix(".exe"))], cwd=tmp, timeout=15, check=True)

print("PASS: FX lease save/reload, cancellation takeover, stale release, and malformed records")
