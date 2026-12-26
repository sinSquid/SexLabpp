#include "SceneSelectPanel.h"
#include <numeric>
#include "Registry/Library.h"
#include "Thread/Interface/SceneHUD.h"

namespace Thread::Interface
{
    using UI::SetWindowFontSize;

    void SceneSelectPanel::Open(SceneHUD& a_hud)
    {
        RebuildEntries(a_hud);
        _searchBuffer[0] = '\0';
        _filteredIndices.clear();
        _hoveredIndex = -1;
        RebuildFilter();
    }

    void SceneSelectPanel::Close()
    {
        FinishAnnotationEdit();
        _filteredIndices.clear();
        _hoveredIndex = -1;
    }

    // ── Handlers ────────────────────────────────────────────────────────────

    void SceneSelectPanel::OnSceneSelected(SceneHUD& a_hud, const std::string& a_sceneId)
    {
        if (a_hud.IsExternalSceneSelect()) {
            Script::DispatchMethodCall(a_hud.GetThreadScript(), "SelectExternalSceneFromHUD",
                a_hud.GetCallback(), RE::BSFixedString{ a_sceneId.c_str() }, a_hud.GetExternalSceneSelectTicket());
            return;
        }
        // Capture the click's UI instance and origin, not the later VM state.
        const auto uiRevision = Script::GetProperty<int>(a_hud.GetThreadScript(), "SceneSelectUIRevision");
        const auto autoClose = Script::GetProperty<bool>(a_hud.GetThreadScript(), "SceneSelectAutoClose");
        Script::DispatchMethodCall(a_hud.GetThreadScript(), "SelectSceneFromHUD",
            a_hud.GetCallback(), RE::BSFixedString{ a_sceneId.c_str() }, int{ uiRevision }, bool{ autoClose });
        _hoveredIndex = -1;
    }

    void SceneSelectPanel::SceneEntry::RefreshTagsLocked()
    {
        tags.clear();
        annotations.clear();
        for (const auto& tag : scene->GetTags().AsVector()) {
            if (!tags.empty())
                tags += ", ";
            tags += tag.c_str();
        }
        for (const auto& annotation : scene->GetTags().GetAnnotations()) {
            if (!annotations.empty())
                annotations += ", ";
            annotations += annotation.c_str();
        }
        annotBuf.clear();
    }

    void SceneSelectPanel::FinishAnnotationEdit()
    {
        if (!_editingAnnotation)
            return;
        _editingAnnotation = false;
        if (_hoveredIndex < 0 || static_cast<size_t>(_hoveredIndex) >= _entries.size())
            return;
        auto& entry = _entries[_hoveredIndex];
        if (!entry.annotBuf.empty() && entry.annotations != entry.annotBuf.data())
            OnAnnotationSave(entry);
    }

    void SceneSelectPanel::OnAnnotationSave(SceneEntry& e)
    {
        const std::string trimmed = [&] {
            std::string s{ e.annotBuf.data() };
            const auto lo = s.find_first_not_of(" \t\r\n");
            if (lo == std::string::npos)
                return std::string{};
            return s.substr(lo, s.find_last_not_of(" \t\r\n") - lo + 1);
        }();
        if (trimmed == e.annotations) {
            e.annotBuf.clear();
            return;
        }
        std::vector<RE::BSFixedString> annotations;
        std::istringstream ss(trimmed);
        std::string token;
        while (std::getline(ss, token, ',')) {
            const auto start = token.find_first_not_of(' ');
            const auto end = token.find_last_not_of(' ');
            if (start != std::string::npos) {
                RE::BSFixedString annotation{ token.substr(start, end - start + 1).c_str() };
                if (std::ranges::find(annotations, annotation) == annotations.end())
                    annotations.push_back(annotation);
            }
        }
        Registry::Library::GetSingleton()->EditSceneIfChanged(e.scene, [&](Registry::Animation::Scene* scene) {
            if (scene->GetTags().GetAnnotations() == annotations)
                return false;
            scene->GetTags().ClearAnnotations();
            for (const auto& annotation : annotations)
                scene->GetTags().AddAnnotation(annotation);
            return true;
        });
        Registry::Library::GetSingleton()->ReadScene(e.scene, [&](const auto*) { e.RefreshTagsLocked(); });
        RebuildFilter(true);
    }

    void SceneSelectPanel::RebuildEntries(SceneHUD& a_hud)
    {
        FinishAnnotationEdit();
        _hoveredIndex = -1;
        auto inst = a_hud.GetThreadInstance();
        if (!inst) {
            _sourceScenes.clear();
            _entries.clear();
            return;
        }
        const auto* active = inst->GetActiveScene();
        auto* lib = Registry::Library::GetSingleton();

        const auto scenes = inst->GetThreadScenes();
        const auto revision = lib->GetSceneEditRevision();
        if (_setupTicket == inst->GetSetupTicket() && std::ranges::equal(scenes, _sourceScenes)) {
            // Names, IDs and packages are immutable. Refresh every copy of an edited scene.
            if (_editRevision != revision) {
                for (auto& entry : _entries) {
                    if (entry.scene->GetLastEditRevision() > _editRevision)
                        lib->ReadScene(entry.scene, [&](const auto*) { entry.RefreshTagsLocked(); });
                }
                _editRevision = revision;
            }
            // The list is name-sorted except for the active entries at its front.
            const auto split = std::ranges::find(_entries, false, &SceneEntry::isActive);
            if (split != _entries.begin() && _entries.front().scene == active)
                return;
            std::inplace_merge(_entries.begin(), split, _entries.end(), [](const auto& left, const auto& right) {
                return left.name < right.name;
            });
            for (auto& entry : _entries)
                entry.isActive = entry.scene == active;
            std::stable_partition(_entries.begin(), _entries.end(), [](const auto& entry) { return entry.isActive; });
            return;
        }

        _sourceScenes.clear();
        _entries.clear();
        _entries.reserve(scenes.size());
        lib->ReadSceneBatch(scenes, [&](const auto* sc, const auto* pkg) {
            auto& e = _entries.emplace_back();
            e.scene = sc;
            e.id = sc->GetId().c_str();
            e.name = sc->GetName();
            e.isActive = (sc == active);
            if (pkg) {
                e.packageName = pkg->GetName().c_str();
                e.author = pkg->GetAuthor().c_str();
            }
            e.RefreshTagsLocked();
        });

        std::ranges::sort(_entries, [](const SceneEntry& a, const SceneEntry& b) {
            if (a.isActive != b.isActive)
                return a.isActive;
            return a.name < b.name;
        });
        _sourceScenes.assign(scenes.begin(), scenes.end());
        _setupTicket = inst->GetSetupTicket();
        _editRevision = revision;
    }

    bool SceneSelectPanel::MatchesFilter(const SceneEntry& a_entry, std::string_view a_filter)
    {
        if (a_filter.empty())
            return true;
        auto containsCaseInsensitive = [&](std::string_view a_text) {
            return std::ranges::search(a_text, a_filter, {}, [](char a_character) { return static_cast<char>(std::tolower(static_cast<unsigned char>(a_character))); }).begin() != a_text.end();
        };
        return containsCaseInsensitive(a_entry.name) || containsCaseInsensitive(a_entry.tags) || containsCaseInsensitive(a_entry.author);
    }

    void SceneSelectPanel::RebuildFilter(bool a_entriesChanged)
    {
        std::string filter{ _searchBuffer };
        std::ranges::transform(filter, filter.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (filter.empty()) {
            _filteredIndices.resize(_entries.size());
            std::iota(_filteredIndices.begin(), _filteredIndices.end(), 0);
        } else if (!a_entriesChanged && filter.starts_with(_lastFilter)) {
            if (filter != _lastFilter)
                std::erase_if(_filteredIndices, [&](int i) { return !MatchesFilter(_entries[i], filter); });
        } else {
            _filteredIndices.clear();
            for (int i = 0; i < static_cast<int>(_entries.size()); ++i)
                if (MatchesFilter(_entries[i], filter))
                    _filteredIndices.push_back(i);
        }
        _lastFilter = std::move(filter);
    }

    // ── Render ────────────────────────────────────────────────────────────────

    void SceneSelectPanel::Render(SceneHUD& a_hud)
    {
        auto& scale = a_hud.GetScale();

        auto* io = ImGuiMCP::GetIO();
        const float dw = io->DisplaySize.x;
        const float dh = io->DisplaySize.y;

        const float panelW = scale.Px(240.0f);
        const float offset = scale.Px(UI::Theme::Geometry.panelTabWidth + UI::Theme::Geometry.panelTabGap);
        const float maxH = dh * 0.8f;
        const float rowH = scale.TextPx(UI::Theme::FontSize.body) + scale.Px(UI::Theme::Spacing.xs);
        const float panelPadding = scale.Px(10.0f);

        // Calculate dynamic list height based on number of entries
        const float maxListH = scale.Px(280.0f);
        const float calculatedListH = std::min(std::max(static_cast<float>(_filteredIndices.size()), 1.0f) * rowH, maxListH);

        ImGuiMCP::SetNextWindowPos(
            ImGuiMCP::ImVec2{ dw - offset, dh * 0.5f }, ImGuiMCP::ImGuiCond_Always, ImGuiMCP::ImVec2{ 1.0f, 0.5f });
        ImGuiMCP::SetNextWindowSizeConstraints(ImGuiMCP::ImVec2{ panelW, rowH }, ImGuiMCP::ImVec2{ panelW, maxH });
        ImGuiMCP::SetNextWindowSize(ImGuiMCP::ImVec2{ panelW, 0.0f }, ImGuiMCP::ImGuiCond_Always);

        constexpr auto kFlags =
            ImGuiMCP::ImGuiWindowFlags_NoTitleBar | ImGuiMCP::ImGuiWindowFlags_NoResize |
            ImGuiMCP::ImGuiWindowFlags_NoMove | ImGuiMCP::ImGuiWindowFlags_NoScrollbar |
            ImGuiMCP::ImGuiWindowFlags_NoCollapse | ImGuiMCP::ImGuiWindowFlags_AlwaysAutoResize;

        if (!ImGuiMCP::Begin("##slpp_SSM", nullptr, kFlags)) {
            ImGuiMCP::End();
            return;
        }

        const ImGuiMCP::ImVec2 winPos = ImGuiMCP::GetWindowPos();

        // ── Scene List with padding
        ImGuiMCP::Dummy(ImGuiMCP::ImVec2{ 0.0f, scale.Px(4.0f) });
        ImGuiMCP::SetCursorPosX(panelPadding);

        SetWindowFontSize(scale.TextPx(UI::Theme::FontSize.compact));

        // Modern scrollbar styling
        ImGuiMCP::PushStyleVar(ImGuiMCP::ImGuiStyleVar_ScrollbarSize, scale.Px(6.0f));
        ImGuiMCP::PushStyleColor(ImGuiMCP::ImGuiCol_ScrollbarBg, UI::Theme::Color.panelBackground);
        ImGuiMCP::PushStyleColor(ImGuiMCP::ImGuiCol_ScrollbarGrab, UI::Theme::ToVec4(UI::Theme::Color.borderSubtle));
        ImGuiMCP::PushStyleColor(ImGuiMCP::ImGuiCol_ScrollbarGrabHovered, UI::Theme::ToVec4(UI::Theme::Color.borderHovered));
        ImGuiMCP::PushStyleColor(ImGuiMCP::ImGuiCol_ScrollbarGrabActive, UI::Theme::ToVec4(UI::Theme::Color.borderActive));

        ImGuiMCP::BeginChild("##slpp_smmSceneList", ImGuiMCP::ImVec2{ panelW - panelPadding * 2.0f, calculatedListH },
            ImGuiMCP::ImGuiChildFlags_None, ImGuiMCP::ImGuiWindowFlags_None);

        int hoveredRowIndex = -1;
        std::optional<std::string> selectedScene;
        const auto drawRow = [&](int i) {
            auto& e = _entries[i];
            ImGuiMCP::PushID(i);

            if (e.isActive)
                ImGuiMCP::PushStyleColor(ImGuiMCP::ImGuiCol_Text, UI::Theme::Color.accent);
            else
                ImGuiMCP::PushStyleColor(ImGuiMCP::ImGuiCol_Text, UI::Theme::ToVec4(UI::Theme::Color.textSecondary));

            ImGuiMCP::SetCursorPosX(ImGuiMCP::GetCursorPosX() + scale.Px(8.0f));
            const bool clicked = UI::SelectableButton(e.name.c_str(), e.isActive,
                ImGuiMCP::ImGuiSelectableFlags_AllowOverlap, ImGuiMCP::ImVec2{ 0.0f, rowH });
            ImGuiMCP::PopStyleColor();

            if (ImGuiMCP::IsItemHovered())
                hoveredRowIndex = i;
            if (clicked && !e.isActive)
                selectedScene = e.id;
            ImGuiMCP::PopID();
        };
        std::unique_ptr<ImGuiMCP::ImGuiListClipper, decltype(&ImGuiMCP::ImGuiListClipperManager::Destroy)> clipper{
            ImGuiMCP::ImGuiListClipperManager::Create(), ImGuiMCP::ImGuiListClipperManager::Destroy
        };
        if (clipper) {
            ImGuiMCP::ImGuiListClipperManager::Begin(clipper.get(), static_cast<int>(_filteredIndices.size()), -1.0f);
            while (ImGuiMCP::ImGuiListClipperManager::Step(clipper.get())) {
                for (int row = clipper->DisplayStart; row < clipper->DisplayEnd; ++row)
                    drawRow(_filteredIndices[row]);
            }
        } else {
            for (int i : _filteredIndices)
                drawRow(i);
        }

        ImGuiMCP::EndChild();

        // Restore scrollbar styles
        ImGuiMCP::PopStyleColor(4);
        ImGuiMCP::PopStyleVar();

        ImGuiMCP::Dummy(ImGuiMCP::ImVec2{ 0.0f, scale.Px(8.0f) });

        // ── Search Section with padding
        SetWindowFontSize(scale.TextPx(UI::Theme::FontSize.body));
        ImGuiMCP::SetCursorPosX(panelPadding);

        const float searchAreaW = panelW - panelPadding * 2.0f;

        // Style search input
        ImGuiMCP::PushStyleColor(ImGuiMCP::ImGuiCol_Text, UI::Theme::ToVec4(UI::Theme::Color.textSecondary));
        SetWindowFontSize(scale.TextPx(UI::Theme::FontSize.caption));

        ImGuiMCP::SetNextItemWidth(searchAreaW);
        if (ImGuiMCP::InputTextWithHint("##slpp_smmSearch", "Tag or scene name...",
                _searchBuffer, sizeof(_searchBuffer))) {
            RebuildFilter(false);
            if (!_editingAnnotation)
                _hoveredIndex = -1;
        }

        const bool searchInputHasFocus = ImGuiMCP::IsItemFocused();

        ImGuiMCP::PopStyleColor();
        SetWindowFontSize(scale.TextPx(UI::Theme::FontSize.body));

        if (searchInputHasFocus && _searchBuffer[0] != '\0' &&
            ImGuiMCP::IsKeyPressed(ImGuiMCP::ImGuiKey_Escape, false)) {
            _searchBuffer[0] = '\0';
            RebuildFilter(false);
            if (!_editingAnnotation)
                _hoveredIndex = -1;
        }

        ImGuiMCP::SetWindowFontScale(1.0f);
        ImGuiMCP::Dummy(ImGuiMCP::ImVec2{ 0.0f, scale.Px(4.0f) });
        ImGuiMCP::End();

        // ── Info card, retained while hovering it or editing annotations
        // Submit the previous editor once more so it can receive focus loss.
        if (!_editingAnnotation && hoveredRowIndex >= 0) {
            _hoveredIndex = hoveredRowIndex;
            _infoCardY = ImGuiMCP::GetMousePos().y - scale.Px(40.0f);
        }
        bool keepInfoCardOpen = hoveredRowIndex >= 0;
        if (_hoveredIndex >= 0 && _hoveredIndex < static_cast<int>(_entries.size())) {
            auto& e = _entries[_hoveredIndex];

            const float cardW = scale.Px(190.0f);
            const float keyW = scale.Px(46.0f);
            const float rowGap = scale.Px(4.0f);
            const float keyFont = scale.TextPx(UI::Theme::FontSize.smallText);
            const float rowFont = scale.TextPx(UI::Theme::FontSize.compact);
            const float tagFont = scale.TextPx(UI::Theme::FontSize.metadata);

            const float cardX = winPos.x - cardW - 6.0f;

            ImGuiMCP::SetNextWindowPos(ImGuiMCP::ImVec2{ cardX, _infoCardY }, ImGuiMCP::ImGuiCond_Always, ImGuiMCP::ImVec2{ 0.0f, 0.0f });
            ImGuiMCP::SetNextWindowSize(ImGuiMCP::ImVec2{ cardW, 0.0f }, ImGuiMCP::ImGuiCond_Always);
            ImGuiMCP::SetNextWindowBgAlpha(0.4f);

            constexpr auto cardFlags =
                ImGuiMCP::ImGuiWindowFlags_NoTitleBar | ImGuiMCP::ImGuiWindowFlags_NoResize |
                ImGuiMCP::ImGuiWindowFlags_NoMove | ImGuiMCP::ImGuiWindowFlags_NoScrollbar |
                ImGuiMCP::ImGuiWindowFlags_NoCollapse | ImGuiMCP::ImGuiWindowFlags_AlwaysAutoResize |
                ImGuiMCP::ImGuiWindowFlags_NoFocusOnAppearing | ImGuiMCP::ImGuiWindowFlags_NoNav;

            if (ImGuiMCP::Begin("##slpp_smmInfoCard", nullptr, cardFlags)) {
                constexpr auto cardHoverFlags =
                    ImGuiMCP::ImGuiHoveredFlags_ChildWindows |
                    ImGuiMCP::ImGuiHoveredFlags_AllowWhenBlockedByActiveItem;
                const auto cardPos = ImGuiMCP::GetWindowPos();
                const auto cardSize = ImGuiMCP::GetWindowSize();
                const auto mousePos = ImGuiMCP::GetMousePos();
                const bool isHoveringBridge =
                    mousePos.x >= cardPos.x + cardSize.x &&
                    mousePos.x <= winPos.x + ImGuiMCP::GetStyle()->WindowPadding.x &&
                    mousePos.y >= cardPos.y && mousePos.y <= cardPos.y + cardSize.y;
                keepInfoCardOpen |= ImGuiMCP::IsWindowHovered(cardHoverFlags) || isHoveringBridge;
                SetWindowFontSize(keyFont);

                auto infoRow = [&](const char* key, const std::string& val, float valFont) {
                    ImGuiMCP::TextColored(UI::Theme::ToVec4(UI::Theme::Color.textSecondary), "%s", key);
                    ImGuiMCP::SameLine(keyW);
                    SetWindowFontSize(valFont);
                    ImGuiMCP::TextColored(UI::Theme::ToVec4(UI::Theme::Color.textMuted), "%s",
                        val.empty() ? "\xE2\x80\x94" : val.c_str());
                    SetWindowFontSize(keyFont);
                    ImGuiMCP::Dummy(ImGuiMCP::ImVec2{ 0.0f, rowGap });
                };

                infoRow("PACK:", e.packageName, rowFont);
                infoRow("AUTHOR:", e.author, rowFont);

                ImGuiMCP::TextColored(UI::Theme::ToVec4(UI::Theme::Color.textSecondary), "TAGS:");
                ImGuiMCP::SameLine(keyW);
                SetWindowFontSize(tagFont);
                ImGuiMCP::PushStyleColor(ImGuiMCP::ImGuiCol_Text, UI::Theme::ToVec4(UI::Theme::Color.textMuted));
                ImGuiMCP::TextWrapped("%s", e.tags.empty() ? "\xE2\x80\x94" : e.tags.c_str());
                ImGuiMCP::PopStyleColor();
                SetWindowFontSize(keyFont);
                ImGuiMCP::Dummy(ImGuiMCP::ImVec2{ 0.0f, rowGap });

                ImGuiMCP::TextColored(UI::Theme::ToVec4(UI::Theme::Color.textSecondary), "ANNOTATIONS");
                SetWindowFontSize(rowFont);
                const float fieldW = cardW - scale.Px(12.0f);
                if (e.annotBuf.empty()) {
                    e.annotBuf.assign(e.annotations.begin(), e.annotations.end());
                    e.annotBuf.push_back('\0');
                }
                const auto resize = [](ImGuiMCP::ImGuiInputTextCallbackData* data) {
                    auto& buffer = *static_cast<std::vector<char>*>(data->UserData);
                    buffer.resize(static_cast<size_t>(data->BufSize));
                    data->Buf = buffer.data();
                    return 0;
                };
                const ImGuiMCP::ImVec2 annotSz{ fieldW,
                    std::clamp(ImGuiMCP::CalcTextSize(e.annotBuf.data(), nullptr, false, fieldW).y + scale.Px(10.0f),
                        scale.Px(26.0f), scale.Px(60.0f)) };

                const float annotCenterX = (cardW - fieldW) * 0.5f;
                ImGuiMCP::SetCursorPosX(annotCenterX);
                ImGuiMCP::PushID(static_cast<const void*>(e.scene));
                const bool submitted = ImGuiMCP::InputTextMultiline("##slpp_annot", e.annotBuf.data(), e.annotBuf.size(), annotSz,
                        ImGuiMCP::ImGuiInputTextFlags_EnterReturnsTrue | ImGuiMCP::ImGuiInputTextFlags_CallbackResize, resize, &e.annotBuf);
                _editingAnnotation = ImGuiMCP::IsItemActive();
                if (submitted || ImGuiMCP::IsItemDeactivatedAfterEdit())
                    OnAnnotationSave(e);
                keepInfoCardOpen |= _editingAnnotation;
                ImGuiMCP::PopID();
            } else {
                // A clipped editor cannot deliver its deactivation event.
                FinishAnnotationEdit();
            }
            ImGuiMCP::End();
        }
        bool isHoveringList = ImGuiMCP::IsWindowHovered(ImGuiMCP::ImGuiHoveredFlags_RootAndChildWindows);
        if (selectedScene) {
            FinishAnnotationEdit();
            OnSceneSelected(a_hud, *selectedScene);
        } else if (!keepInfoCardOpen && !isHoveringList) {
            _hoveredIndex = -1;
        }
    }
}
