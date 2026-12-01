"""Exercise expression masks, FX clock sampling, and device actions in production PSC bodies."""
import itertools
import unittest

from full_review_papyrus_1111 import Array, NS, call, engine


class UpdatePerformance(unittest.TestCase):
    def test_expression_filter_reads_only_as_many_registered_aliases_as_mask_accepts(self):
        class Visited(Array):
            def __init__(self, values):
                super().__init__(values)
                self.reads = []

            def __getitem__(self, index):
                self.reads.append(index)
                return super().__getitem__(index)

        slot = lambda enabled: NS(Registered=True, Enabled=enabled, HasTag=lambda tag:tag=='x',
                                  PhasesFemale=1, PhasesMale=0)
        aliases = Visited([None, NS(Registered=False),slot(True),None,slot(False),slot(True)]+[None]*900)
        for count, female, expected, visits in ((0,True,[],[]),(1,True,[True],[0,1,2]),
                                                (2,True,[True,False],[0,1,2,3,4]),
                                                (3,False,[False,False,False],list(range(6)))):
            with self.subTest(count=count,female=female):
                aliases.reads.clear()
                arrays = []
                result, _ = call('sslExpressionSlots','GetByTag',dict(
                    Slotted=count,Tag='x',ForFemale=female,Utility=NS(CreateBoolArray=lambda n:Array([False]*n)),
                    GetAliases=lambda:arrays.append(True) or aliases,GetList=lambda mask:list(mask)))
                self.assertEqual(arrays,[True] if count else [])
                self.assertEqual(result,expected)
                self.assertEqual(aliases.reads,visits)

    def test_fx_batches_read_live_clock_and_limit_once(self):
        now, scale, limit = [9.0], [20.0], [10.0]
        types, lookups, scales, limits, intervals, removed = [], [], [], [], [], []
        timescale = NS(GetValue=lambda:scales.append(scale[0]) or scale[0])
        def get_form(form_id, plugin):
            lookups.append((form_id,plugin))
            return timescale
        actor=NS(IsSwimming=lambda:False)
        env=dict(targetRef=actor, ActorLib=NS(APPLIED_TEXTURE_LIST='fx',FX_ALL=-1,
                                             RemoveCumFxLocked=lambda a,i:removed.append(i)),
                 _lastGameTime=8.0, _timeScaleGlobal=None, Game=NS(GetFormFromFile=get_form),
                 Utility=NS(GetCurrentGameTime=lambda:now[0]),
                 StorageUtil=NS(IntListToArray=lambda *args:Array(types)),
                 sslSystemConfig=NS(GetSettingFlt=lambda key:limits.append(key) or limit[0],
                                    GetSettingBool=lambda key:True),
                 AccumulateAppliedSeconds=lambda a,i,t,l,s:intervals.append((i,t,l,s)) or 15.0)
        body=engine['body']('sslActorCumEffect','UpdateTrackedFx').replace(' as GlobalVariable','')
        engine['execute'](body,env)
        self.assertEqual((lookups,scales,limits,intervals),([],[],[],[]))
        self.assertEqual(env['_lastGameTime'],9.0)
        now[0]=10.0
        types[:]=[0,1,2]
        engine['execute'](body,env)
        self.assertEqual(intervals,[(i,10.,9.,20.) for i in types])
        self.assertEqual(removed,[0,1,2])
        now[0]=8.; scale[0]=0.25; limit[0]=20.
        engine['execute'](body,env)
        self.assertEqual(intervals[-3:],[(i,8.,10.,1.) for i in types])
        self.assertEqual((scales,limits,lookups),([20.,0.25],['fCumTimer']*2,[(0x3A,'Skyrim.esm')]))
        self.assertEqual(removed,[0,1,2])
        actor.IsSwimming=lambda:True
        engine['execute'](body,env)
        self.assertEqual(removed[-1],-1)
        self.assertEqual(len(scales),2)

    def test_device_strength_only_when_a_channel_starts(self):
        player=object()
        for old_g,old_a,new_g,new_a in itertools.product((False,True),repeat=4):
            with self.subTest(previous=(old_g,old_a),current=(new_g,new_a)):
                commands,settings=[],[]
                device=NS(IsLovenseInstalled=lambda:True,
                          StopAllActions=lambda:commands.append(('stop-all',)),
                          StartGenitalAction=lambda n:commands.append(('start-g',n)),
                          StartAnalAction=lambda n:commands.append(('start-a',n)),
                          StopGenitalAction=lambda b:commands.append(('stop-g',b)),
                          StopAnalAction=lambda b:commands.append(('stop-a',b)))
                env=dict(_ActorRef=player,_PlayerRef=player,_LovenseGenital=old_g,_LovenseAnal=old_a,
                         IsGenitalInteraction=lambda:new_g,IsAnalPenetrated=lambda:new_a,
                         sslSystemConfig=NS(GetSettingInt=lambda key:settings.append(key) or 7),
                         sslLovense=device)
                call('sslActorAlias','RefreshLovenseActions',env)
                if not new_g and not new_a and (old_g or old_a):
                    expected=[('stop-all',)]
                else:
                    expected=[]
                    if new_g and not old_g:expected.append(('start-g',7))
                    if old_g and not new_g:expected.append(('stop-g',not new_a))
                    if new_a and not old_a:expected.append(('start-a',7))
                    if old_a and not new_a:expected.append(('stop-a',not new_g))
                self.assertEqual(commands,expected)
                self.assertEqual(settings,['iLovenseStrength'] if any(x[0].startswith('start') for x in expected) else [])
                self.assertEqual((env['_LovenseGenital'],env['_LovenseAnal']),(new_g,new_a))

    def test_device_strength_follows_the_start_after_an_interleaved_stop(self):
        player=object()
        calls=[]
        env=dict(_ActorRef=player,_PlayerRef=player,_LovenseGenital=True,_LovenseAnal=True,
                 IsGenitalInteraction=lambda:False,IsAnalPenetrated=lambda:True)
        def stop(filter_generic):
            calls.append(('stop',filter_generic))
            env['_LovenseAnal']=False
        env['sslLovense']=NS(IsLovenseInstalled=lambda:True,StopGenitalAction=stop,
                            StartAnalAction=lambda n:calls.append(('start',n)))
        env['sslSystemConfig']=NS(GetSettingInt=lambda key:calls.append(('read',key)) or 7)
        call('sslActorAlias','RefreshLovenseActions',env)
        self.assertEqual(calls,[('stop',False),('read','iLovenseStrength'),('start',7)])

    def test_gender_independent_flags_skip_native_sex_query(self):
        thread=NS(pHandJob=0,pFootJob=1,pOral=2,pVaginal=3,pGrinding=4,
                  aAnal=5,aVaginal=6,aGrinding=7,aSkullfuck=8,pLickingShaft=9)
        for index in range(11):
            for sex in (0,1,2):
                reads=[]
                result,_=call('sslActorAlias','IsGenitalInteraction',dict(
                    _CurrentInteractions=Array(i==index for i in range(10)),_Thread=thread,_ActorRef=1,
                    SexLabRegistry=NS(GetSex=lambda *a:reads.append(sex) or sex)))
                self.assertEqual(result,index<3 or (index in (3,4) and sex!=0) or (5<=index<=9 and sex!=1))
                self.assertEqual(reads,[] if index<3 else [sex])


if __name__=='__main__':
    unittest.main()
