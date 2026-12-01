#pragma once

#include <atomic>
#include <shared_mutex>
#include <vector>

namespace Thread::Collision
{
    class CollisionHandler final : public Singleton<CollisionHandler>
    {
      public:
        static void Install();
        static void AddActor(RE::FormID a_actor);
        static void RemoveActor(RE::FormID a_actor);
        static void Clear();

        [[nodiscard]] static bool HasActor(RE::FormID a_actor);

      private:
        template <class T>
        struct MoveHavokHook;

        // Caller holds _mutex.
        static bool ApplyControllerLock(RE::Actor* a_actor);
        static void ConfigureControllerForNoCollision(RE::bhkCharacterController* a_controller);
        static void DisableRigidBodyPhysics(RE::Actor* a_actor);
        static void RestoreRigidBodyPhysics(RE::FormID a_actor);
        static void SetFootIKEnabled(RE::Actor* a_actor, bool a_enabled);

        static bool* IsCollisionEnabled(
            RE::hkpCollidableCollidableFilter* a_this,
            bool* a_result,
            const RE::hkpCollidable* a_collidableA,
            const RE::hkpCollidable* a_collidableB);

        static void Hook_ApplyMovementDelta(RE::Actor* a_actor, float a_delta);

        static inline REL::Relocation<decltype(IsCollisionEnabled)> _IsCollisionEnabled;
        static inline REL::Relocation<decltype(Hook_ApplyMovementDelta)> _originalApplyMovementDelta;

        // Writers publish under _mutex. Only an empty cache bypasses the locked path.
        static inline std::atomic_bool _hasActors{ false };
        static inline std::vector<RE::FormID> _cache;
        static inline std::shared_mutex _mutex;
    };
}
