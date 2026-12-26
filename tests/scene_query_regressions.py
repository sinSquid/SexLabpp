"""Exercise the changed PSC functions with the repository's Papyrus stand-ins."""
import re
import subprocess
import sys
import unittest
from full_review_papyrus_1111 import Array, NS, ROOT, call, engine


class SceneQueries(unittest.TestCase):
    def test_stable_priority(self):
        actors = ['b', 'a', 'c', 'd', 'e']
        genders = dict(a=0, b=1, c=1, d=2, e=3)
        for female, expected in ((True, 'bcade'), (False, 'abcde')):
            result, _ = call('sslThreadLibrary', 'SortActors', dict(
                Positions=Array(actors), FemaleFirst=female, PapyrusUtil=NS(RemoveActor=lambda a, _: Array(a)),
                sslActorLibrary=NS(GetSexAll=lambda a: Array(genders[x] for x in a)),
                IsLesserGender=lambda i,n,f: call('sslThreadLibrary','IsLesserGender',dict(i=i,n=n,abFemaleFirst=f))[0]))
            self.assertEqual(result, list(expected))

    def test_quickstart_preserves_scene_parameters_and_marks_victim(self):
        # The fixture translator replaces ! as an operator even inside strings.
        body = engine['body']('SexLabFramework', 'QuickStart').replace('!Aggressive', r'\x21Aggressive')
        for victim, original, expected in (
            (None, "", ""), (None, "Other", "Other"),
            ("actor1", "", "!Aggressive"), ("actor1", "Other", "Other,!Aggressive"),
        ):
            result, _ = engine['execute'](body, dict(
                Actor1='actor1', Actor2='actor2', Actor3=None, Actor4=None, Actor5=None,
                Victim=victim, Hook='hook', AnimationTags=original,
                SexLabUtil=NS(MakeActorArray=lambda *actors: Array(a for a in actors if a)),
                StartScene=lambda actors,tags,marked,asHook:(actors,tags,marked,asHook)))
            self.assertEqual(result, (['actor1','actor2'],expected,victim,'hook'))

    def test_legacy_interaction_indices_match_native(self):
        script = (ROOT/'dist/Source/Scripts/SexLabThread.psc').read_text(encoding='utf-8')
        native = (ROOT/'src/Thread/Interaction/Interaction.h').read_text(encoding='utf-8')
        for name in ('aFootJob', 'pFootJob', 'aHandJob', 'pHandJob'):
            value = re.search(rf'(?im)^int Property {name}\s*=\s*(\d+)', script)[1]
            self.assertEqual(value, re.search(rf'(?m)^\s*{name}\s*=\s*(\d+)', native)[1])

    def test_bed_filter_preserves_other_options(self):
        util = NS(RemoveString=lambda a,s: Array(x for x in a if x != s),
                  PushString=lambda a,s: Array([*a,s]), ClearEmpty=lambda a:Array(x for x in a if x))
        for bed, excluded in ((True, ('Furniture','Standing')), (False, ('BedOnly',))):
            for pattern in (lambda key: ['~'+key], lambda key:[key,'~'+key,key,'-'+key]):
                initial = ['~Other'] + [v for key in excluded for v in pattern(key)]
                result, _ = call('sslAnimationSlots','GetByDefaultTags',dict(
                    Males=1,Females=1,UsingBed=bed,Tags='',TagsSuppressed='',RequireAll=False,IsAggressive=False,
                    RestrictAggressive=False,SexLabUtil=NS(MergeSplitTags=lambda *args:Array(initial)),PapyrusUtil=util,
                    ExcludeDefaultTag=lambda tags,key:call('sslAnimationSlots','ExcludeDefaultTag',
                        dict(akTags=tags,asTag=key,PapyrusUtil=util))[0],
                    AsBaseAnimation=lambda v:v,GetByTypeImpl=lambda *args:args[-1]))
                self.assertCountEqual(result, ['~Other', *['-'+key for key in excluded]])

    def test_animation_tag_override_forwards_native_result(self):
        for method, adding in (('AddTag', True), ('RemoveTag', False)):
            for changed in (True, False):
                requests = []
                def update(*args):
                    requests.append(args)
                    return changed
                result, _ = call('sslBaseAnimation', method, dict(Registry='scene', Tag='custom',
                    SexLabRegistry=NS(TrySetSceneAnnotation=update)))
                self.assertEqual(requests, [('scene', 'custom', adding)])
                self.assertIs(result, changed)

    def test_empty_and_duplicate_tags(self):
        env = dict(Tags=Array(), PapyrusUtil=NS(PushString=lambda a,s:Array([*a,s]),
                                                RemoveString=lambda a,s:Array(x for x in a if x!=s)))
        env['HasTag'] = lambda tag: call('sslBaseObject','HasTag',dict(Tag=tag,Tags=env['Tags']))[0]
        for fn, tag, expected in [('HasTag','X',False),('AddTag','',False),('RemoveTag','X',False),
                                  ('AddTag','X',True),('AddTag','X',False),('HasTag','X',True),
                                  ('RemoveTag','X',True),('RemoveTag','X',False)]:
            env['Tag'] = tag
            self.assertEqual(call('sslBaseObject',fn,env)[0],expected)

    def test_voice_slots_stay_bound_through_overlapping_callbacks(self):
        class Voice:
            def __init__(self):
                self.Registry = ''

            @property
            def Registered(self):
                return bool(self.Registry)

            def BindBackendVoice(self, value):
                self.Registry = value

        aliases = Array([Voice(), Voice(), Voice()])
        profiles, callbacks, enabled = [], [], []
        high = [-1]
        def sync(items):
            _, local = call('sslVoiceSlots','SyncVoiceAliases',dict(
                aliases=items,GetAllVoices=lambda _:Array(sorted(profiles)),
                Utility=NS(CreateStringArray=lambda n:Array(['']*n)),_lastBoundVoiceSlot=high[0],
                OrderVoiceSlots=lambda bound,names:Array(dict.fromkeys(
                    v for v in [*bound,*names] if v and v in names))))
            high[0] = local['_lastBoundVoiceSlot']

        def lookup(items, name):
            return call('sslVoiceSlots','FindVoiceSlot',dict(aliases=items,registrar=name))[0]

        creates = []
        def create(name):
            creates.append(name)
            if name in profiles:
                return False
            profiles.append(name)
            return True

        def register(name):
            result, local = call('sslVoiceSlots','Register',dict(Registrar=name,AcquireVoiceLock=lambda:None,
                GetAliases=lambda:aliases,SyncVoiceAliases=sync,FindVoiceSlot=lookup,
                sslBaseVoice=NS(InitializeVoiceObject=create),_lastBoundVoiceSlot=high[0]))
            high[0] = local['_lastBoundVoiceSlot']
            return result

        def on_callback(name, index, *_):
            callbacks.append((name,index))
            if name == 'Zulu':
                register_voice('Alpha')
                sync(aliases)

        def register_voice(name):
            return call('sslVoiceSlots','RegisterVoice',dict(Registrar=name,
                FindByRegistrar=lambda n:lookup(aliases,n),Register=register,
                GetBySlot=lambda i:aliases[i] if i>=0 else None,
                sslBaseVoice=NS(SetEnabled=lambda n,v:enabled.append((n,v))),
                sslObjectFactory=NS(SendCallback=on_callback), CallbackForm=None, CallbackAlias=None))[0]

        self.assertIs(register_voice('Zulu'),aliases[0])
        self.assertEqual(callbacks,[('Zulu',0),('Alpha',1)])
        self.assertEqual([aliases[i].Registry for _,i in callbacks], ['Zulu','Alpha'])
        self.assertEqual(enabled,[('Zulu',True),('Alpha',True)])
        self.assertEqual(register('Zulu'),-1)
        self.assertEqual(creates,['Zulu','Alpha'])
        self.assertEqual(register('Bravo'),2)
        self.assertEqual(register('Full'),-1)
        profiles.remove('Alpha')
        sync(aliases)
        self.assertEqual([v.Registry for v in aliases],['Zulu','Bravo',''])
        self.assertEqual(register('Free'),2)
        profiles[:] = ['', 'Zulu']
        sync(aliases)
        self.assertEqual([v.Registry for v in aliases],['Zulu','',''])
        profiles[:] = ['']
        sync(aliases)
        self.assertEqual([v.Registry for v in aliases],['','',''])

    def test_voice_list_reads_slot_count_once(self):
        class Env(dict):
            reads = 0

            def __getitem__(self, key):
                if key == 'Slotted':
                    self.reads += 1
                return super().__getitem__(key)

        def collect(valid, aliases, limit, first, preserveMask):
            return call("sslVoiceSlots", "CollectVoiceSlots", dict(
                Valid=valid, aliases=aliases, limit=limit, first=first, preserveMask=preserveMask,
                PapyrusUtil=NS(CountBool=lambda a,v:a.count(v)),
                sslUtility=NS(VoiceArray=lambda n:Array([None]*n))))[0]
        env = Env(Valid=Array([True,False,True,True]),Slotted=4,
                  CollectVoiceSlots=collect, GetAliases=lambda:Array(range(4)))
        result, _ = call('sslVoiceSlots','GetList',env)
        self.assertEqual(result,[3,2,0])
        self.assertEqual(env.reads,1)

    def test_voice_list_only_selects_registered_surviving_indices(self):
        class Mask(Array):
            def RFind(self, value, start):
                return next((i for i in range(start,-1,-1) if self[i] == value),-1)

        for length, slots, enabled in (
                (0,0,[]), (1,0,[0]), (3,2,[2]), (3,2,[0,2]), (5,10,[1,4]),
                (101,101,range(101)), (206,203,range(0,206,2)), (202,101,range(202))):
            for choose in (min,max):
                with self.subTest(length=length,slots=slots,choose=choose):
                    mask = Mask(i in enabled for i in range(length))
                    initial = mask[:]
                    reads = []
                    def read_slot(index):
                        self.assertLess(index,slots)
                        self.assertTrue(mask[index])
                        reads.append(index)
                        return index
                    class Aliases(Array):
                        def __getitem__(self, index):
                            return read_slot(index)
                    def collect(valid, aliases, limit, first, preserveMask):
                        return call("sslVoiceSlots", "CollectVoiceSlots", dict(
                            Valid=valid, aliases=aliases, limit=limit,first=first,preserveMask=preserveMask,
                            Utility=NS(RandomInt=choose), PapyrusUtil=NS(
                                CountBool=lambda a,v:a.count(v),ResizeBoolArray=lambda a,n:Mask(a[:n])),
                            sslUtility=NS(VoiceArray=lambda n:Array([None]*n))))[0]
                    result,_ = call("sslVoiceSlots","GetList",dict(Valid=mask,Slotted=slots,
                        GetAliases=lambda:Aliases(range(slots)),CollectVoiceSlots=collect))
                    self.assertEqual(mask, initial)
                    self.assertEqual(len(reads),min(100,sum(initial[:slots])))
                    self.assertEqual(reads,sorted(set(reads)))
                    self.assertEqual(result or [],reads[::-1])

    def test_reset_deadline_and_load(self):
        env = dict(Utility=NS(GetCurrentRealTime=lambda:35), _nextSceneResetAt=35.5,
                   _sceneResetSyncPending=False,_animationSyncPending=False,asNewScene='s',
                   PlaybackRevision=7,ResetSceneAtStage=lambda *args:False,Log=lambda *args:None)
        self.assertTrue(call('sslThreadModel','ResetScene',env)[0])
        env['Utility'].GetCurrentRealTime = lambda:35.5
        self.assertFalse(call('sslThreadModel','ResetScene',env)[0])
        env['_nextSceneResetAt'] = 12345678
        call('sslThreadModel','ClearSceneResetDeadline',env)
        self.assertEqual(env['_nextSceneResetAt'],0)

    def test_hash_cli(self):
        tool = [sys.executable,str(ROOT/'scripts/hashing.py')]
        value = 87960930222080
        self.assertEqual(subprocess.check_output(tool+['-d',str(value)]),
                         subprocess.check_output(tool+['-b',format(value,'055b')]))
        self.assertIn(b'Human',subprocess.check_output(tool+['-b','101']))
        for invalid in ('-1', str(1<<55)):
            self.assertNotEqual(subprocess.run(tool+['-d',invalid],capture_output=True).returncode,0)


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]])
