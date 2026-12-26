#pragma once

#include <glm/gtc/quaternion.hpp>

struct ObjectBound
{
    static RE::NiPointer<RE::NiCollisionObject> GetCollisionNodeRecurse(RE::NiNode* a_node, size_t a_recurse);
    struct Sample;
    static std::optional<Sample> Capture(RE::NiNode* a_niobj);
    static std::optional<ObjectBound> MakeBoundingBox(RE::NiNode* a_niobj);

  public:
    ObjectBound() = default;
    ObjectBound(glm::vec3 pBoundMin, glm::vec3 pBoundMax, glm::vec3 pWorldBoundMin, glm::vec3 pWorldBoundMax, glm::vec3 pRotation) :
      boundMin(pBoundMin), boundMax(pBoundMax), worldBoundMin(pWorldBoundMin), worldBoundMax(pWorldBoundMax), rotation(pRotation) {}
    ~ObjectBound() = default;

  public:
    glm::vec3 GetCenterWorld() const;
    bool IsPointInside(float a_x, float a_y, float a_z) const;
    bool IsPointInside(const glm::vec3& a_point) const;
    bool IsPointInside(const RE::NiPoint3& a_point) const;
    bool IsValid() const;

    glm::vec3 boundMin{ glm::vec3() };
    glm::vec3 boundMax{ glm::vec3() };
    glm::vec3 worldBoundMin{ glm::vec3() };
    glm::vec3 worldBoundMax{ glm::vec3() };
    glm::vec3 rotation{ glm::vec3() };
};

// A frame snapshot owns only values. Projection never touches a live Havok body or skeleton.
struct ObjectBound::Sample
{
    ObjectBound local{};
    glm::vec3 bodyPosition{};
    glm::vec3 localTranslation{};
    std::optional<glm::quat> localRotation;
    std::optional<RE::NiMatrix3> parentRotation;

    ObjectBound Project() const;
};
