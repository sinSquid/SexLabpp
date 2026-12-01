"""Compile extracted collision disable/restore paths with controller stand-ins.

This reproduces the unsafe proxy-to-rigid-body route, not Skyrim's ABI or Havok.
--baseline-ref HEAD verifies that the pre-fix production path fails the cases.
Run from an MSVC developer shell; no Mod linking, packaging or deployment.
"""
from pathlib import Path
import argparse
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--baseline-ref')
args = parser.parse_args()
path = 'src/Thread/Collision/CollisionHandler.cpp'
source = (subprocess.check_output(['git', 'show', args.baseline_ref + ':' + path], cwd=ROOT).decode('utf-8-sig')
          if args.baseline_ref else (ROOT / path).read_text(encoding='utf-8-sig'))


def function(signature):
    start = source.index(signature)
    end, depth = source.index('{', start) + 1, 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


code = r'''
#include <algorithm>
#include <atomic>
#include <cassert>
#include <mutex>
#include <shared_mutex>
#include <vector>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <unordered_map>
namespace RE {
using FormID = uint32_t;
enum class CHARACTER_FLAGS : uint32_t { kNotPushablePermanent=1, kPossiblePathObstacle=2 };
enum class hkpCharacterStateType { kOnGround, kSwimming };
struct Flags {
 uint32_t bits=2;
 uint32_t underlying()const{return bits;}
 void set(CHARACTER_FLAGS f){bits|=uint32_t(f);}
 void reset(CHARACTER_FLAGS f){bits&=~uint32_t(f);}
 Flags& operator=(CHARACTER_FLAGS f){bits=uint32_t(f);return *this;}
};
template<class T> struct Pointer {
 T* p=nullptr;
 Pointer()=default;
 explicit Pointer(T* v):p(v){}
 T* get()const{return p;}
 void reset(){p=nullptr;}
};
template<class T> using NiPointer=Pointer<T>;
template<class T> using hkRefPtr=Pointer<T>;
struct Vector { float m128_f32[4]{}; };
struct Motion {
 bool valid=true;
 struct {Vector quad;} inertiaAndMassInv;
 float gravityFactor=.3f;
 void SetMassInv(float v){
  if(!valid)throw std::logic_error("proxy phantom used as a rigid body motion");
  inertiaAndMassInv.quad.m128_f32[3]=v;
 }
};
struct hkpRigidBody { Motion motion; void* GetCollidableRW(){return this;} };
struct hkReferencedObject { virtual ~hkReferencedObject()=default; };
struct hkpCharacterRigidBody:hkReferencedObject { hkpRigidBody* character=nullptr; };
struct bhkCharacterController {
 virtual ~bhkCharacterController()=default;
 hkpRigidBody* genericResult=nullptr;
 int genericCalls=0;
 hkpRigidBody* GetRigidBody(){++genericCalls;return genericResult;}
 Flags flags;
 struct {hkpCharacterStateType currentState=hkpCharacterStateType::kOnGround;} context;
 float pitchAngle=.2f,rollAngle=.4f,calculatePitchTimer=8;
 struct {Vector surfaceVelocity;} surfaceInfo;
};
struct bhkCharRigidBodyController:bhkCharacterController {
 struct {Pointer<hkReferencedObject> referencedObject;} charRigidBody;
};
struct bhkCharProxyController:bhkCharacterController {};
struct Process { Pointer<bhkCharacterController> charController; };
struct Actor { FormID id; Process* process; Process* GetMiddleHighProcess(){return process;} FormID GetFormID(){return id;} };
struct TESForm { template<class T> static T* LookupByID(FormID){return nullptr;} };
}
template<class T,class U>T skyrim_cast(U* p){return dynamic_cast<T>(p);}
struct PhysicsState {
 RE::NiPointer<RE::bhkCharacterController> controller;
 RE::hkRefPtr<RE::hkpRigidBody> rigidBody;
 uint32_t flags=0;
 RE::hkpCharacterStateType characterState=RE::hkpCharacterStateType::kOnGround;
 float pitchAngle=0,rollAngle=0,calculatePitchTimer=0,massInverse=0,gravityFactor=0;
};
std::unordered_map<RE::FormID,PhysicsState> physicsStates;
constexpr uint32_t kOwnedControllerFlags=3;
void ZeroVector4(RE::Vector& v){v={};}
struct CollisionHandler {
 static void DisableRigidBodyPhysics(RE::Actor*);
 static void RestoreRigidBodyPhysics(RE::Actor*);
 static void RestoreRigidBodyPhysics(RE::FormID);
 static void Clear();
 static void AddActor(RE::FormID);
 static bool HasActor(RE::FormID);
 static void RemoveActor(RE::FormID);
 static void SetFootIKEnabled(RE::Actor*,bool) {}
 static bool ApplyControllerLock(RE::Actor*);
 static void Hook_ApplyMovementDelta(RE::Actor*,float);
 static inline std::atomic_bool _hasActors{false};
 static inline std::vector<RE::FormID> _cache;
 static inline std::shared_mutex _mutex;
 static inline int moved = 0;
 static inline auto _originalApplyMovementDelta = [](RE::Actor*,float) { ++moved; };
 static void ConfigureControllerForNoCollision(RE::bhkCharacterController*) {}
};
'''
if 'RE::hkpRigidBody* GetControllerRigidBody(' in source:
    code += function('RE::hkpRigidBody* GetControllerRigidBody(')
if 'void RestoreCapturedController(' in source:
    code += function('void RestoreCapturedController(')
    code += function('void RestoreCapturedBody(')
code += function('void CollisionHandler::DisableRigidBodyPhysics(')
code += function('void CollisionHandler::RestoreRigidBodyPhysics(')
if 'void CollisionHandler::RestoreRigidBodyPhysics(RE::FormID' in source:
    code += 'void restorePhysics(RE::Actor* actor) { CollisionHandler::RestoreRigidBodyPhysics(actor->GetFormID()); }'
else:
    code += 'void restorePhysics(RE::Actor* actor) { CollisionHandler::RestoreRigidBodyPhysics(actor); }'
if not args.baseline_ref:
    code += function('void CollisionHandler::Clear(')
    code += function('void CollisionHandler::AddActor(')
    code += function('bool CollisionHandler::HasActor(')
    code += function('void CollisionHandler::RemoveActor(')
    code += function('bool CollisionHandler::ApplyControllerLock(')
    code += function('void CollisionHandler::Hook_ApplyMovementDelta(')
    code += r'''
void testReattachRestoresCapturedResources() {
  RE::hkpRigidBody originalBody, replacementBody;
  originalBody.motion.inertiaAndMassInv.quad.m128_f32[3]=.02f;
  replacementBody.motion.inertiaAndMassInv.quad.m128_f32[3]=.08f;
  RE::hkpCharacterRigidBody originalWrapper,replacementWrapper;
  originalWrapper.character=&originalBody;
  replacementWrapper.character=&replacementBody;
  RE::bhkCharRigidBodyController originalController,replacementController;
  originalController.charRigidBody.referencedObject=RE::Pointer<RE::hkReferencedObject>{&originalWrapper};
  replacementController.charRigidBody.referencedObject=RE::Pointer<RE::hkReferencedObject>{&replacementWrapper};
  RE::Process process{RE::Pointer<RE::bhkCharacterController>{&originalController}};
  RE::Actor actor{888,&process};
  CollisionHandler::DisableRigidBodyPhysics(&actor);
  process.charController=RE::Pointer<RE::bhkCharacterController>{&replacementController};
  CollisionHandler::DisableRigidBodyPhysics(&actor);
  assert(originalController.flags.underlying()==2);
  assert(originalBody.motion.inertiaAndMassInv.quad.m128_f32[3]==.02f && originalBody.motion.gravityFactor==.3f);
  process.charController=RE::Pointer<RE::bhkCharacterController>{&originalController};
  CollisionHandler::DisableRigidBodyPhysics(&actor);
  assert(replacementController.flags.underlying()==2);
  assert(replacementBody.motion.inertiaAndMassInv.quad.m128_f32[3]==.08f && replacementBody.motion.gravityFactor==.3f);

  originalWrapper.character=nullptr;
  CollisionHandler::DisableRigidBodyPhysics(&actor);
  assert(originalBody.motion.inertiaAndMassInv.quad.m128_f32[3]==.02f && originalBody.motion.gravityFactor==.3f);
  originalWrapper.character=&replacementBody;
  CollisionHandler::DisableRigidBodyPhysics(&actor);
  originalWrapper.character=&originalBody;
  CollisionHandler::DisableRigidBodyPhysics(&actor);
  assert(replacementBody.motion.inertiaAndMassInv.quad.m128_f32[3]==.08f && replacementBody.motion.gravityFactor==.3f);

  process.charController.reset();
  restorePhysics(&actor);
  assert(originalController.flags.underlying()==2);
  assert(originalBody.motion.inertiaAndMassInv.quad.m128_f32[3]==.02f && originalBody.motion.gravityFactor==.3f);
  physicsStates.erase(actor.id);
}
void testUnresolvedActorCleanup() {
  // Keep the captured resources alive independently of the actor lookup.
  for (bool clear : {false,true}) {
    RE::hkpRigidBody body;
    body.motion.inertiaAndMassInv.quad.m128_f32[3]=.03f;
    RE::hkpCharacterRigidBody wrapper;
    wrapper.character=&body;
    RE::bhkCharRigidBodyController orphan;
    orphan.charRigidBody.referencedObject=RE::Pointer<RE::hkReferencedObject>{&wrapper};
    RE::Process process{RE::Pointer<RE::bhkCharacterController>{&orphan}};
    RE::Actor actor{756,&process};
    CollisionHandler::_cache={actor.id};
    CollisionHandler::_hasActors = true;
    CollisionHandler::DisableRigidBodyPhysics(&actor);
    if (clear) CollisionHandler::Clear();
    else CollisionHandler::RemoveActor(actor.id);
    assert(orphan.flags.underlying()==2);
    assert(body.motion.inertiaAndMassInv.quad.m128_f32[3]==.03f && body.motion.gravityFactor==.3f);
    assert(!physicsStates.contains(actor.id));
    assert(!CollisionHandler::_hasActors);
  }
}
void testMovementFallback() {
  RE::Actor actor{23,nullptr};
  CollisionHandler::_cache.clear();
  CollisionHandler::_hasActors = false;
  CollisionHandler::Hook_ApplyMovementDelta(&actor, 1.0f);
  assert(CollisionHandler::moved==1 && physicsStates.empty());
  CollisionHandler::moved=0;
  CollisionHandler::AddActor(actor.id);
  CollisionHandler::AddActor(actor.id);
  CollisionHandler::AddActor(369);
  assert(CollisionHandler::_cache.size()==2 && CollisionHandler::HasActor(actor.id));
  CollisionHandler::RemoveActor(actor.id);
  assert(!CollisionHandler::HasActor(actor.id) && CollisionHandler::HasActor(369));
  CollisionHandler::RemoveActor(369);
  assert(!CollisionHandler::_hasActors);
  CollisionHandler::AddActor(actor.id);
  assert(CollisionHandler::_hasActors);
  CollisionHandler::Hook_ApplyMovementDelta(&actor, 1.0f);
  assert(CollisionHandler::moved==1);
  RE::Process process{};
  actor.process=&process;
  CollisionHandler::Hook_ApplyMovementDelta(&actor, 1.0f);
  assert(CollisionHandler::moved==2);
  RE::bhkCharProxyController proxy;
  process.charController=RE::Pointer<RE::bhkCharacterController>{&proxy};
  CollisionHandler::Hook_ApplyMovementDelta(&actor, 1.0f);
  assert(CollisionHandler::moved==2 && proxy.flags.underlying()==1);
}
'''
else:
    code += 'void testMovementFallback() {}\nvoid testReattachRestoresCapturedResources() {}\nvoid testUnresolvedActorCleanup() {}'

code += r'''
int main(){
 try {
  testMovementFallback();
  testReattachRestoresCapturedResources();
  testUnresolvedActorCleanup();
  RE::hkpRigidBody phantom;
  phantom.motion.valid=false;
  RE::bhkCharProxyController proxy;
  proxy.genericResult=&phantom;
  RE::Process process{RE::Pointer<RE::bhkCharacterController>{&proxy}};
  RE::Actor actor{14,&process};
  CollisionHandler::DisableRigidBodyPhysics(&actor);
  restorePhysics(&actor);
  assert(proxy.genericCalls==0); // A proxy must never enter the generic rigid-body route.
  assert(proxy.flags.underlying()==2);
  assert(phantom.motion.gravityFactor==.3f);
  RE::bhkCharRigidBodyController rigid;
  process.charController=RE::Pointer<RE::bhkCharacterController>{&rigid};
  CollisionHandler::DisableRigidBodyPhysics(&actor); // Missing Havok wrapper.
  restorePhysics(&actor);
  RE::hkpCharacterRigidBody wrapper;
  rigid.charRigidBody.referencedObject=RE::Pointer<RE::hkReferencedObject>{&wrapper};
  CollisionHandler::DisableRigidBodyPhysics(&actor); // Missing character body.
  RE::hkpRigidBody body;
  body.motion.inertiaAndMassInv.quad.m128_f32[3]=.02f;
  wrapper.character=&body;
  CollisionHandler::DisableRigidBodyPhysics(&actor);
  CollisionHandler::DisableRigidBodyPhysics(&actor); // Keep the pristine snapshot.
  assert(body.motion.inertiaAndMassInv.quad.m128_f32[3]==0);
  assert(body.motion.gravityFactor==0);
  restorePhysics(&actor);
  assert(body.motion.inertiaAndMassInv.quad.m128_f32[3]==.02f);
  assert(body.motion.gravityFactor==.3f);
  body.motion.inertiaAndMassInv.quad.m128_f32[3]=.04f;
  body.motion.gravityFactor=.6f;
  restorePhysics(&actor); // Keep another owner's edits.
  assert(body.motion.inertiaAndMassInv.quad.m128_f32[3]==.04f && body.motion.gravityFactor==.6f);
  RE::hkpRigidBody replacement;
  replacement.motion.inertiaAndMassInv.quad.m128_f32[3]=.08f;
  wrapper.character=&replacement;
  restorePhysics(&actor); // Never restore into a replacement body.
  assert(replacement.motion.inertiaAndMassInv.quad.m128_f32[3]==.08f);
  process.charController=RE::Pointer<RE::bhkCharacterController>{&proxy};
  restorePhysics(&actor); // Or into a replacement controller.
  process.charController.reset();
  CollisionHandler::DisableRigidBodyPhysics(&actor);
  restorePhysics(&actor);
  actor.process=nullptr;
  CollisionHandler::DisableRigidBodyPhysics(&actor);
  restorePhysics(&actor);
  assert(rigid.genericCalls==0 && proxy.genericCalls==0);
  std::cout<<"PASS: proxy, rigid body, missing body, repeated disable, replacement, reattachment, unresolved actors and restore ownership\n";
 }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
}
'''
with tempfile.TemporaryDirectory(prefix='collision-controller-') as tmp:
    cpp, exe = Path(tmp) / 'collision.cpp', Path(tmp) / 'collision.exe'
    cpp.write_text(code, encoding='utf-8')
    result = subprocess.run([os.environ.get('CXX', 'cl'), '/nologo', '/std:c++latest', '/EHsc', '/W4', '/WX', str(cpp), '/Fe:' + str(exe)],
                            cwd=tmp, capture_output=True, text=True)
    if result.returncode:
        print(result.stdout + result.stderr)
        raise SystemExit(result.returncode)
    result = subprocess.run([str(exe)], cwd=tmp, capture_output=True, text=True)
    print(result.stdout + result.stderr, end='')
    raise SystemExit(result.returncode)
