#pragma once
#include <atomic>
#include <functional>
#include <memory>
#include <type_traits>
#include <vector>

#include "Position.h"

namespace Registry::Animation
{
    namespace Legacy
    {
        struct Scene;
        struct Stage;
    }

    struct Stage
    {
      public:
        Stage(std::ifstream& a_stream, std::string_view a_eventHash, uint8_t a_version);
        Stage(const Legacy::Stage& a_legacyStage, std::string_view a_eventHash);
        ~Stage() = default;

        void Save(YAML::Node& a_node) const;
        void Load(const YAML::Node& a_node);

        _NODISCARD const RE::BSFixedString& GetId() const { return id; }

        _NODISCARD RE::BSFixedString GetAnimationEvent(size_t n) const;
        _NODISCARD std::vector<RE::BSFixedString> GetAnimationEvents() const;
        _NODISCARD auto&& GetPositions(this auto&& self) { return self.positions; }
        _NODISCARD std::vector<Stage*> GetOutgoingEdges();
        _NODISCARD std::vector<const Stage*> GetOutgoingEdges() const;
        template <typename Self, typename Fn>
        bool ForEachOutgoingEdge(this Self&& self, Fn&& a_visitor)
        {
            using Ptr = std::conditional_t<std::is_const_v<std::remove_reference_t<Self>>, const Stage*, Stage*>;
            for (const auto& edge : self.outgoingEdges) {
                if (const auto stage = edge.lock()) {
                    if (std::invoke(a_visitor, static_cast<Ptr>(stage.get())))
                        return true;
                }
            }
            return false;
        }
        _NODISCARD bool HasOutgoingEdges() const;
        _NODISCARD size_t GetNumOutgoingEdges() const;

        _NODISCARD const TagData& GetTags() const { return tags; }
        _NODISCARD uint16_t GetSimilarityMask() const;
        bool AddAnnotation(const RE::BSFixedString& a_tag);
        bool RemoveAnnotation(const RE::BSFixedString& a_tag);
        _NODISCARD float GetFixedDuration() const { return fixedDuration; }
        _NODISCARD std::string_view GetNavigationText() const { return navigationText; }

        _NODISCARD std::vector<const Stage*> GetLongestPath() const;
        _NODISCARD std::vector<const Stage*> GetShortestPath() const;

        void AddOutgoingEdge(const std::shared_ptr<Stage>& a_stage) { outgoingEdges.push_back(a_stage); }

      private:
        RE::BSFixedString id{};
        std::string_view eventHash{ "" };
        std::vector<Position> positions{};
        std::vector<std::weak_ptr<Stage>> outgoingEdges{};

        TagData tags{};
        float fixedDuration{ 0.0f };
        // Tag mutations hold the registry write lock. Concurrent readers can fill the same mask.
        static constexpr uint16_t invalidMask = 0x8000;
        mutable std::atomic<uint16_t> similarityMask{ invalidMask };
        std::string navigationText{ "" };
    };
}
