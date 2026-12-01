#include "sslActorLibrary.h"

#include "Registry/Library.h"
#include "Registry/Validation.h"
#include "UserData/StripData.h"

#include <unordered_set>

namespace Papyrus::ActorLibrary
{
    namespace
    {
        struct FxMutation
        {
            uint32_t token;
            StackID owner;

            bool operator==(const FxMutation&) const = default;
        };

        std::mutex fxMutationMutex;
        std::unordered_map<RE::FormID, FxMutation> fxMutations;
        uint32_t nextFxMutationToken = 0;
    }

    int32_t TryBeginFxMutation(VM* a_vm, StackID a_stackID, RE::StaticFunctionTag*, RE::Actor* a_actor)
    {
        if (!a_actor)
            return 0;
        const auto id = a_actor->GetFormID();
        std::unique_lock lock{ fxMutationMutex };
        auto where = fxMutations.find(id);
        if (where != fxMutations.end()) {
            const auto previous = where->second;
            lock.unlock();

            // A cancelled Papyrus stack cannot reach EndFxMutation. Look up
            // the owner without holding the mutex that other VM calls take.
            RE::BSScript::Stack* owner = nullptr;
            auto* vm = static_cast<RE::BSScript::Internal::VirtualMachine*>(a_vm);
            if (vm->GetStackByID(previous.owner, &owner))
                return 0;

            lock.lock();
            where = fxMutations.find(id);
            if (where != fxMutations.end()) {
                if (where->second != previous)
                    return 0;
                fxMutations.erase(where);
            }
        }

        do {
            if (++nextFxMutationToken == 0)
                ++nextFxMutationToken;
        } while (std::ranges::any_of(fxMutations, [](const auto& entry) {
            return entry.second.token == nextFxMutationToken;
        }));
        fxMutations.emplace(id, FxMutation{ nextFxMutationToken, a_stackID });
        return static_cast<int32_t>(nextFxMutationToken);
    }

    void EndFxMutation(RE::StaticFunctionTag*, RE::Actor* a_actor, int32_t a_token)
    {
        if (a_token == 0)
            return;
        const auto token = static_cast<uint32_t>(a_token);
        const std::lock_guard lock{ fxMutationMutex };
        const auto where = a_actor ? fxMutations.find(a_actor->GetFormID()) :
            std::ranges::find_if(fxMutations, [&](const auto& entry) { return entry.second.token == token; });
        if (where != fxMutations.end() && where->second.token == token)
            fxMutations.erase(where);
    }

    void SaveFxMutations(SKSE::SerializationInterface* a_intfc)
    {
        const std::lock_guard lock{ fxMutationMutex };
        if (!a_intfc->WriteRecordData(static_cast<uint32_t>(fxMutations.size()))) {
            logger::error("Unable to write FX mutation count");
            return;
        }
        for (const auto& [id, mutation] : fxMutations) {
            if (!a_intfc->WriteRecordData(id) || !a_intfc->WriteRecordData(mutation.token) ||
                !a_intfc->WriteRecordData(mutation.owner)) {
                logger::error("Unable to write FX mutation");
                return;
            }
        }
    }

    void LoadFxMutations(SKSE::SerializationInterface* a_intfc, uint32_t a_length)
    {
        constexpr uint32_t entrySize = 3 * sizeof(uint32_t);
        static_assert(sizeof(RE::FormID) == sizeof(uint32_t) && sizeof(StackID) == sizeof(uint32_t));
        uint32_t count = 0;
        if (a_length < sizeof(count) || (a_length - sizeof(count)) % entrySize != 0 ||
            a_intfc->ReadRecordData(count) != sizeof(count) || count != (a_length - sizeof(count)) / entrySize) {
            logger::warn("Invalid FX mutation record length");
            return;
        }

        decltype(fxMutations) loaded;
        std::unordered_set<uint32_t> seenTokens;
        uint32_t highestToken = 0;
        for (uint32_t i = 0; i < count; ++i) {
            RE::FormID savedID = 0;
            FxMutation mutation{};
            if (a_intfc->ReadRecordData(savedID) != sizeof(savedID) ||
                a_intfc->ReadRecordData(mutation.token) != sizeof(mutation.token) ||
                a_intfc->ReadRecordData(mutation.owner) != sizeof(mutation.owner) ||
                mutation.token == 0 || !seenTokens.insert(mutation.token).second) {
                logger::warn("Invalid FX mutation entry");
                return;
            }
            highestToken = std::max(highestToken, mutation.token);
            RE::FormID id = 0;
            if (savedID == 0 || !a_intfc->ResolveFormID(savedID, id) || id == 0)
                continue;
            if (!loaded.emplace(id, mutation).second) {
                logger::warn("Duplicate actor in FX mutation record");
                return;
            }
        }

        const std::lock_guard lock{ fxMutationMutex };
        fxMutations.swap(loaded);
        nextFxMutationToken = std::max(nextFxMutationToken, highestToken);
    }

    void ClearFxMutations()
    {
        const std::lock_guard lock{ fxMutationMutex };
        fxMutations.clear();
    }

    int32_t ValidateActorImpl(VM* a_vm, StackID a_stackID, RE::StaticFunctionTag*, RE::Actor* a_actor)
    {
        if (!a_actor) {
            a_vm->TraceStack("Cannot validate a none reference", a_stackID);
            return -1;
        }
        const auto code = Registry::IsValidActorImpl(a_actor);
        return code == 0 ? -2 : code;
    }

    void WriteStrip(VM* a_vm, StackID a_stackID, RE::StaticFunctionTag*, RE::TESForm* a_form, bool a_neverstrip)
    {
        if (!a_form) {
            a_vm->TraceStack("Cannot write strip settings for a none reference", a_stackID);
            return;
        }
        const auto strip = a_neverstrip ? UserData::Strip::NoStrip : UserData::Strip::Always;
        UserData::StripData::GetSingleton()->AddArmor(a_form, strip);
    }

    void EraseStrip(VM* a_vm, StackID a_stackID, RE::StaticFunctionTag*, RE::TESForm* a_form)
    {
        if (!a_form) {
            a_vm->TraceStack("Cannot erase strip setting of a none reference", a_stackID);
            return;
        }
        UserData::StripData::GetSingleton()->RemoveArmor(a_form);
    }

    void EraseStripAll(RE::StaticFunctionTag*)
    {
        UserData::StripData::GetSingleton()->RemoveArmorAll();
    }

    int32_t CheckStrip(VM* a_vm, StackID a_stackID, RE::StaticFunctionTag*, RE::TESForm* a_form)
    {
        if (!a_form) {
            a_vm->TraceStack("Cannot check strip settings for none reference", a_stackID);
            return 0;
        }
        switch (UserData::StripData::GetSingleton()->CheckStrip(a_form)) {
        case UserData::Strip::NoStrip:
            return -1;
        case UserData::Strip::Always:
            return 1;
        default:
            return 0;
        }
    }

    std::vector<RE::TESForm*> UnequipSlots(VM* a_vm, StackID a_stackID, RE::StaticFunctionTag*, RE::Actor* a_reference, uint32_t a_slotmask)
    {
        if (!a_reference) {
            a_vm->TraceStack("Cannot retrieve hdt spell from a none reference", a_stackID);
            return {};
        }
        std::vector<RE::TESForm*> ret{};
        const auto& manager = RE::ActorEquipManager::GetSingleton();
        const auto cstrip = UserData::StripData::GetSingleton();
        const auto& inventory = a_reference->GetInventory();
        for (const auto& [form, data] : inventory) {
            if (form->Is(RE::FormType::LeveledItem) || !data.second->IsWorn()) {
                continue;
            }
            const auto strip = [&]() {
                manager->UnequipObject(a_reference, form);
                ret.push_back(form);
            };
            switch (cstrip->CheckStrip(form)) {
            case UserData::Strip::NoStrip:
                continue;
            case UserData::Strip::Always:
                strip();
                continue;
            }
            const auto& biped = form->As<RE::BGSBipedObjectForm>();
            if (biped) {
                const auto& slots = biped->GetSlotMask().underlying();
                if (slots & a_slotmask) {
                    strip();
                    continue;
                }
            }
        }
        return ret;
    }

    bool HasVehicle(VM* a_vm, StackID a_stackID, RE::StaticFunctionTag*, RE::Actor* a_actor)
    {
        if (!a_actor) {
            a_vm->TraceStack("Actor is none", a_stackID);
            return false;
        }
        return a_actor->GetActorRuntimeData().unk1E8;
    }

    RE::BSFixedString PickRandomFxSet(VM* a_vm, StackID a_stackID, RE::StaticFunctionTag*, RE::Actor* a_actor, int32_t a_type)
    {
        if (!a_actor) {
            a_vm->TraceStack("Actor is none", a_stackID);
            return "";
        }
        const auto fx = Registry::Library::GetSingleton();
        if (a_type < 0 || a_type >= Registry::Library::NUM_FX_TYPES) {
            a_vm->TraceStack("Invalid FX type", a_stackID);
            return "";
        }
        const auto fxType = static_cast<Registry::Library::FxType>(a_type);
        const auto fxSet = fx->PickRandomFxSet(a_actor, fxType);
        if (fxSet.empty()) {
            a_vm->TraceStack("FX set is empty or invalid", a_stackID);
            return "";
        }
        return fxSet;
    }

    static void AppendFxAreaNames(std::vector<RE::BSFixedString>& a_names, REX::EnumSet<Registry::Library::FxArea> a_areas)
    {
        for (const auto& [area, name] : magic_enum::enum_entries<Registry::Library::FxArea>()) {
            if (a_areas.all(area)) {
                a_names.emplace_back(name);
            }
        }
    }

    std::vector<RE::BSFixedString> PickFxSetWithAreas(VM* a_vm, StackID a_stackID, RE::StaticFunctionTag*, RE::Actor* a_actor, int32_t a_type)
    {
        if (!a_actor) {
            a_vm->TraceStack("Actor is none", a_stackID);
            return {};
        }
        if (a_type < 0 || a_type >= Registry::Library::NUM_FX_TYPES) {
            a_vm->TraceStack("Invalid FX type", a_stackID);
            return {};
        }
        const auto type = static_cast<Registry::Library::FxType>(a_type);
        const auto* profile = Registry::Library::GetSingleton()->PickRandomFxProfile(a_actor, type);
        if (!profile) {
            return {};
        }
        std::vector<RE::BSFixedString> result{ profile->path };
        AppendFxAreaNames(result, profile->areas);
        return result;
    }

    int32_t GetFxSetCount(VM* a_vm, StackID a_stackID, RE::StaticFunctionTag*, int32_t a_type, RE::BSFixedString asSet)
    {
        const auto fx = Registry::Library::GetSingleton();
        if (a_type < 0 || a_type >= Registry::Library::NUM_FX_TYPES) {
            a_vm->TraceStack("Invalid FX type", a_stackID);
            return -1;
        }
        const auto fxType = static_cast<Registry::Library::FxType>(a_type);
        const auto count = fx->GetFxCount(fxType, asSet);
        if (count == 0) {
            a_vm->TraceStack("FX set is empty or invalid", a_stackID);
            return -1;
        }
        return count;
    }

    std::vector<RE::BSFixedString> GetFxSetAreas(VM* a_vm, StackID a_stackID, RE::StaticFunctionTag*, RE::Actor* a_actor, int32_t a_type, RE::BSFixedString asSet)
    {
        if (!a_actor) {
            a_vm->TraceStack("Actor is none", a_stackID);
            return {};
        }
        if (a_type < 0 || a_type >= Registry::Library::NUM_FX_TYPES) {
            a_vm->TraceStack("Invalid FX type", a_stackID);
            return {};
        }
        const auto fxType = static_cast<Registry::Library::FxType>(a_type);
        const auto areas = Registry::Library::GetSingleton()->GetFxAreas(a_actor, fxType, asSet);
        std::vector<RE::BSFixedString> ret{};
        AppendFxAreaNames(ret, areas);
        return ret;
    }

}  // namespace Papyrus::ActorLibrary
