#pragma once
namespace Registry::Animation
{
    struct Scene;
}

namespace Thread::Interface
{
    class SceneHUD;

    class SceneSelectPanel final
    {
      public:
        void Open(SceneHUD& a_hud);
        void Close();
        void Render(SceneHUD& a_hud);
        void RebuildEntries(SceneHUD& a_hud);
        void RebuildFilter(bool a_entriesChanged = true);

      private:
        struct SceneEntry
        {
            const Registry::Animation::Scene* scene{};
            std::string id;
            std::string name;
            std::string packageName;
            std::string author;
            std::string tags;
            std::string annotations;
            bool isActive{ false };
            std::vector<char> annotBuf;

            void RefreshTagsLocked();
        };

        void OnSceneSelected(SceneHUD& a_hud, const std::string& a_sceneId);
        void FinishAnnotationEdit();
        void OnAnnotationSave(SceneEntry& a_entry);

        static bool MatchesFilter(const SceneEntry& a_entry, std::string_view a_filter);

        std::vector<SceneEntry> _entries;
        std::vector<const Registry::Animation::Scene*> _sourceScenes;
        uint64_t _setupTicket{};
        uint64_t _editRevision{};
        char _searchBuffer[128]{};
        int _hoveredIndex{ -1 };
        bool _editingAnnotation{ false };
        float _infoCardY{ 0.0f };

        std::string _lastFilter;
        std::vector<int> _filteredIndices;
    };
}
