#include "Stage.h"

#include <queue>
#include <unordered_map>
#include <unordered_set>

#include "Registry/Animation/Legacy/Animation.h"
#include "Registry/Util/Decode.h"

namespace Registry::Animation
{
    Stage::Stage(std::ifstream& a_stream, std::string_view a_eventHash, uint8_t a_version) :
      eventHash(a_eventHash)
    {
        std::string rawId(Decode::ID_SIZE, '\0');
        a_stream.read(rawId.data(), Decode::ID_SIZE);
        id = rawId;

        const auto positionCount = Decode::Read<uint64_t>(a_stream);
        positions.reserve(positionCount);
        for (uint64_t i = 0; i < positionCount; i++) {
            positions.emplace_back(a_stream, a_version);
        }

        Decode::Read(a_stream, fixedDuration);
        Decode::Read(a_stream, navigationText);
        tags = TagData{ a_stream };
    }

    Stage::Stage(const Legacy::Stage& a_legacyStage, std::string_view a_eventHash) :
      id(a_legacyStage.id),
      eventHash(a_eventHash),
      positions(a_legacyStage.positions | std::views::transform([](const auto& pos) { return Position{ pos }; }) | std::ranges::to<std::vector>()),
      tags(a_legacyStage.tags),
      fixedDuration(a_legacyStage.fixedlength),
      navigationText(a_legacyStage.navtext)
    {}

    void Stage::Save(YAML::Node& a_node) const
    {
        if (!tags.GetAnnotations().empty()) {
            auto annotationsNode = a_node["annotations"];
            tags.Save(annotationsNode);
        }
        for (size_t i = 0; i < positions.size(); i++) {
            auto node = a_node[i];
            positions[i].Save(node);
        }
    }

    void Stage::Load(const YAML::Node& a_node)
    {
        if (auto annotations = a_node["annotations"]; annotations.IsDefined()) {
            similarityMask.store(invalidMask, std::memory_order_relaxed);
            tags.Load(annotations);
        }
        for (size_t i = 0; i < positions.size(); i++) {
            if (auto node = a_node[i]; node.IsDefined()) {
                positions[i].Load(node);
            }
        }
    }

    uint16_t Stage::GetSimilarityMask() const
    {
        const auto cached = similarityMask.load(std::memory_order_relaxed);
        if (cached != invalidMask)
            return cached;
        // Keep the same tag order as sslThreadModel.CheckSpecificStageTags.
        static const std::array<RE::BSFixedString, 13> keys{
            "Oral", "Vaginal", "Anal", "Furniture", "Toys", "Magic", "Lying",
            "Standing", "Forced", "Unconscious", "PosTagged", "PosFast", "PosSlow"
        };
        uint16_t mask = 0;
        for (size_t i = 0; i < keys.size(); ++i) {
            if (tags.HasTag(keys[i]))
                mask |= static_cast<uint16_t>(1u << i);
        }
        similarityMask.store(mask, std::memory_order_relaxed);
        return mask;
    }

    bool Stage::AddAnnotation(const RE::BSFixedString& a_tag)
    {
        similarityMask.store(invalidMask, std::memory_order_relaxed);
        return tags.AddAnnotation(a_tag);
    }

    bool Stage::RemoveAnnotation(const RE::BSFixedString& a_tag)
    {
        similarityMask.store(invalidMask, std::memory_order_relaxed);
        return tags.RemoveAnnotation(a_tag);
    }

    RE::BSFixedString Stage::GetAnimationEvent(size_t n) const
    {
        assert(n < positions.size());
        return std::format("{}{}", eventHash, positions[n].GetEvent().data());
    }

    std::vector<Stage*> Stage::GetOutgoingEdges()
    {
        std::vector<Stage*> ret{};
        ret.reserve(outgoingEdges.size());
        ForEachOutgoingEdge([&](Stage* stage) { ret.push_back(stage); return false; });
        return ret;
    }

    std::vector<const Stage*> Stage::GetOutgoingEdges() const
    {
        std::vector<const Stage*> ret{};
        ret.reserve(outgoingEdges.size());
        ForEachOutgoingEdge([&](const Stage* stage) { ret.push_back(stage); return false; });
        return ret;
    }

    bool Stage::HasOutgoingEdges() const
    {
        return std::ranges::any_of(outgoingEdges, [](const auto& edge) { return !edge.expired(); });
    }

    size_t Stage::GetNumOutgoingEdges() const
    {
        return static_cast<size_t>(std::ranges::count_if(outgoingEdges, [](const auto& edge) { return !edge.expired(); }));
    }


    std::vector<RE::BSFixedString> Stage::GetAnimationEvents() const
    {
        return positions | std::views::transform([this](const auto& pos) {
            return RE::BSFixedString{ std::format("{}{}", eventHash, pos.GetEvent().data()) };
        }) | std::ranges::to<std::vector>();
    }

    std::vector<const Stage*> Stage::GetLongestPath() const
    {
        // A zero length marks a node on the current DFS stack.
        struct Suffix
        {
            size_t length{};
            const Stage* next{};
        };
        std::unordered_map<const Stage*, Suffix> memo;
        const auto measure = [&](this auto&& self, const Stage* stage) -> size_t {
            auto [it, inserted] = memo.try_emplace(stage);
            if (!inserted)
                return it->second.length;

            auto& suffix = it->second;  // references survive a rehash
            size_t best = 1;
            const bool cycle = stage->ForEachOutgoingEdge([&](const Stage* next) {
                // Self-loops never extend a simple path and need no cyclic fallback.
                if (next == stage)
                    return false;
                const auto length = self(next);
                if (!length)
                    return true;
                if (length + 1 > best) {
                    best = length + 1;
                    suffix.next = next;
                }
                return false;
            });
            if (cycle)
                return 0;
            suffix.length = best;
            return best;
        };

        std::vector<const Stage*> result;
        if (const auto length = measure(this)) {
            result.reserve(length);
            for (auto* stage = this; stage; stage = memo.at(stage).next)
                result.push_back(stage);
            return result;
        }

        // Cyclic graphs require path-local membership. Keep the first longest path.
        std::vector<const Stage*> path;
        std::unordered_set<const Stage*> inPath;
        const auto visit = [&](this auto&& self, const Stage* stage) -> void {
            if (!inPath.insert(stage).second)
                return;
            path.push_back(stage);
            if (path.size() > result.size())
                result = path;
            stage->ForEachOutgoingEdge([&](const Stage* next) {
                self(next);
                return false;
            });
            path.pop_back();
            inPath.erase(stage);
        };
        visit(this);
        return result;
    }

    std::vector<const Stage*> Stage::GetShortestPath() const
    {
        std::queue<const Stage*> queue{};
        std::unordered_set<const Stage*> visited{};
        std::unordered_map<const Stage*, const Stage*> parent{};

        const auto reconstructPath = [&](const Stage* end) {
            std::vector<const Stage*> path{};
            for (const Stage* current = end; current != nullptr;) {
                path.push_back(current);
                if (current == this) {
                    break;
                }
                current = parent[current];
            }
            std::ranges::reverse(path);
            return path;
        };

        queue.push(this);
        visited.insert(this);

        while (!queue.empty()) {
            const auto* stage = queue.front();
            queue.pop();

            bool hasEdges = false;
            stage->ForEachOutgoingEdge([&](const auto* edge) {
                hasEdges = true;
                if (visited.insert(edge).second) {
                    parent[edge] = stage;
                    queue.push(edge);
                }
                return false;
            });
            if (!hasEdges) {
                return reconstructPath(stage);
            }
        }
        return { this };
    }
}
