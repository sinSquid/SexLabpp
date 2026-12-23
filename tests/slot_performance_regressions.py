"""Exercise the production legacy slot scripts with the repository's Papyrus stand-ins."""
import unittest

from full_review_papyrus_1111 import Array, NS, call


class ExpressionSlot:
    GOTTA_LOVE_PEOPLE_WHO_THINK_REGISTRATION_FUNCTIONS_ARE_JUST_DECORATION = "<registration marker>"

    def __init__(self, name):
        self.name = name
        self.writes = []
        self.manual_registrations = []

    @property
    def Registry(self):
        return self.name

    @Registry.setter
    def Registry(self, name):
        marker = self.GOTTA_LOVE_PEOPLE_WHO_THINK_REGISTRATION_FUNCTIONS_ARE_JUST_DECORATION
        if not self.name and name and name != marker:
            self.manual_registrations.append(name)
        self.writes.append(name)
        self.name = name


class SlotPerformance(unittest.TestCase):
    def test_refresh_only_rebinds_changed_profiles(self):
        original, changed, empty = map(ExpressionSlot, ('Alpha', 'Old', ''))
        aliases = Array([None, original, None, changed, empty])
        for iteration in range(2):
            call('sslExpressionSlots', 'SyncBackend', dict(
                GetAliases=lambda: aliases, GetAllProfileIDs=lambda: Array(['Alpha','Beta','Gamma'])))
            self.assertEqual(original.writes,[])
            for slot, expected in ((changed,'Beta'),(empty,'Gamma')):
                self.assertEqual(slot.writes,[slot.GOTTA_LOVE_PEOPLE_WHO_THINK_REGISTRATION_FUNCTIONS_ARE_JUST_DECORATION,expected])
                self.assertEqual(slot.manual_registrations,[])
            self.assertEqual([s.Registry for s in aliases if s],['Alpha','Beta','Gamma'])

    def test_legacy_pagination_uses_one_page_count(self):
        class Env(dict):
            direct_count_reads = 0
            def __getitem__(self,key):
                if key=='Slotted':
                    self.direct_count_reads += 1
                return super().__getitem__(key)

        arrays = NS(**{name:lambda n:Array([None]*n) for name in ('AnimationArray','ExpressionArray','VoiceArray')})
        for script in ('sslAnimationSlots','sslExpressionSlots','sslVoiceSlots'):
            for count, page_size, page in ((0,3,1),(4,2,1),(4,2,2),(4,2,3),(5,2,3),(5,2,4),
                                            (5,2,0),(5,0,2),(5,999,1)):
                with self.subTest(script=script,count=count,page_size=page_size,page=page):
                    registered = Array(NS(Registered=True,id=i) for i in range(count))
                    # Expression pagination skips non-expression and unregistered aliases.
                    aliases = Array([None,NS(Registered=False),*registered]) if script=='sslExpressionSlots' else registered
                    width = min(128,max(1,page_size))
                    pages = (count+width-1)//width
                    lookups = []
                    def row(index):
                        self.assertIn(index,range(count))
                        return registered[index]
                    env = Env(page=page, perpage=page_size, Slotted=count,
                              SyncBackend=lambda:None,SyncBackEnd=lambda:None,GetAliases=lambda:aliases,GetNthAlias=row,GetBySlot=row,
                              PageCount=lambda n:lookups.append(n) or pages,
                              PapyrusUtil=NS(ClampInt=lambda n,lo,hi:min(hi,max(lo,n))), sslUtility=arrays)
                    output, _ = call(script,'GetSlots',env)
                    if script=='sslVoiceSlots':
                        self.assertEqual(lookups,[])
                        self.assertEqual(env.direct_count_reads,int(page>=1))
                    else:
                        self.assertEqual(lookups,[width])
                        self.assertEqual(env.direct_count_reads,int(page in range(1,pages+1)))
                    expected = registered[(page-1)*width:page*width] if page in range(1,pages+1) else []
                    self.assertEqual(output,expected)

    def test_page_counts_and_empty_last_page(self):
        clamp = NS(ClampInt=lambda x,a,b:max(a,min(b,x)))
        for name in ('sslAnimationSlots','sslVoiceSlots'):
            for n,width,expected in [(0,125,0),(125,125,1),(250,125,2),(251,125,3),(129,999,2),(4,0,4)]:
                actual,_ = call(name,'PageCount',dict(Slotted=n,perpage=width,PapyrusUtil=clamp))
                self.assertEqual(int(actual),expected)

    def test_voice_queries_use_one_registry_read(self):
        class Env(dict):
            reads = 0
            def __getitem__(self,key):
                if key == 'Slotted':
                    self.reads += 1
                return super().__getitem__(key)
        slots = Array(NS(Name=str(i), Registered=True, Enabled=i!=2, Creature=i==1, Gender=-1)
                      for i in range(5))
        util = NS(CreateBoolArray=lambda n:Array([False]*n), CreateStringArray=lambda n:Array(['']*n),
                  ResizeStringArray=lambda a,n:Array(a[:n]))
        def collect(valid,aliases,limit,first):
            return call('sslVoiceSlots','CollectVoiceSlots', dict(Valid=valid,aliases=aliases,limit=limit,first=first,
                PapyrusUtil=NS(CountBool=lambda a,b:a.count(b)),sslUtility=NS(VoiceArray=lambda n:Array([None]*n))))[0]
        for fn,expected in [('GetAllGender',[slots[3],slots[0]]),('GetNormalSlotNames',['$SSL_Random','0','2','3'])]:
            env=Env(Slotted=4,GetAliases=lambda:slots,Utility=util,Gender=0,WithRandom=True,CollectVoiceSlots=collect)
            self.assertEqual(call('sslVoiceSlots',fn,env)[0], expected)
            self.assertEqual(env.reads,1)

    def test_sparse_voice_list_reuses_first_match(self):
        class Mask(Array):
            searches = 0
            def Find(self, value, start=0):
                if start == 0:
                    self.searches += 1
                return super().Find(value, start)
        valid = Mask([False]*90+[True])
        def collect(mask,aliases,limit,first,preserveMask):
            return call('sslVoiceSlots','CollectVoiceSlots',dict(Valid=mask,aliases=aliases,limit=limit,first=first,preserveMask=preserveMask,
                PapyrusUtil=NS(CountBool=lambda a,b:a.count(b)),sslUtility=NS(VoiceArray=lambda n:Array([None]*n))))[0]
        out,_=call('sslVoiceSlots','GetList',dict(Valid=valid,GetAliases=lambda:Array(range(91)),
            Slotted=91,CollectVoiceSlots=collect))
        self.assertEqual(out,[90])
        self.assertEqual(valid.searches,1)

    def test_large_voice_selection_preserves_caller_mask(self):
        class Mask(Array):
            def RFind(self,value,end):
                return max(i for i in range(end+1) if self[i]==value)
        mask=Mask([True]*102)
        aliases=Array(range(102))
        def collect(valid,slots,limit,first,preserveMask):
            return call('sslVoiceSlots','CollectVoiceSlots',dict(Valid=valid,aliases=slots,limit=limit,
                first=first,preserveMask=preserveMask,Utility=NS(RandomInt=lambda first,last:first),
                PapyrusUtil=NS(CountBool=lambda a,b:a.count(b),ResizeBoolArray=lambda a,n:Mask(a[:n])),
                sslUtility=NS(VoiceArray=lambda n:Array([None]*n))))[0]
        for _ in range(2):
            output,_=call('sslVoiceSlots','GetList',dict(Valid=mask,GetAliases=lambda:aliases,
                Slotted=102,CollectVoiceSlots=collect))
            self.assertEqual(output,list(range(101,1,-1)))
            self.assertEqual(mask,[True]*102)

    def test_balanced_tag_merge(self):
        from full_review_papyrus_1111 import engine
        body=engine['body']('sslAnimationSlots','CollectSlotTags').replace(' / 2',' // 2')
        merged_sizes=[]
        def merge(a,b,_):
            merged_sizes.append(len(a)+len(b))
            return Array(dict.fromkeys([*a,*b]))
        util=NS(MergeStringArray=merge)
        def collect(aliases,first,last,ActorCount,IgnoreDisabled):
            return engine['execute'](body,dict(aliases=aliases,first=first,last=last,ActorCount=ActorCount,
                IgnoreDisabled=IgnoreDisabled,CollectSlotTags=collect,PapyrusUtil=util))[0]
        slots=Array(NS(Enabled=i%2==0,PositionCount=i%3,GetRawTags=lambda i=i:Array([str(i),'shared'])) for i in range(129))
        slots[6]=None
        for size in (0,1,16,17,64,129):
            for count,ignore in [(-1,True),(1,False),(0,True)]:
                expected=list(dict.fromkeys(tag for x in reversed(slots[:size]) if x and
                    (not ignore or x.Enabled) and count in (-1,x.PositionCount) for tag in x.GetRawTags()))
                self.assertEqual(collect(slots,0,size,count,ignore),expected)

        merged_sizes.clear()
        collect(slots,0,len(slots),-1,False)
        # 128 populated slots. A growing-prefix merge processes over 8000 elements.
        self.assertLess(sum(merged_sizes),4096)

    def test_pages_stay_in_bounds_if_slots_changed(self):
        clamp = NS(ClampInt=lambda n, low, high: max(low, min(n, high)))
        def allocate(n):
            self.assertIn(n,range(3))
            return Array([None] * n)

        arrays = NS(VoiceArray=allocate, ExpressionArray=allocate, AnimationArray=allocate)
        for script in ('sslAnimationSlots', 'sslVoiceSlots', 'sslExpressionSlots'):
            for count, pages in ((1,2),(1,3),(5,2),(5,3)):
                with self.subTest(script=script, count=count, pages=pages):
                    registered = Array(NS(Registered=True, id=i) for i in range(count))
                    result, _ = call(script,'GetSlots',dict(page=2, perpage=2,
                        PageCount=lambda width:pages, Slotted=count, SyncBackend=lambda:None, SyncBackEnd=lambda:None,
                        GetAliases=lambda:registered, GetNthAlias=registered.__getitem__,
                        GetBySlot=registered.__getitem__, PapyrusUtil=clamp, sslUtility=arrays))
                    self.assertEqual(result,registered[2:4])

    def test_public_animation_slot_lookup_is_called_once_per_index(self):
        records = [NS(Enabled=True), None, NS(Enabled=False), NS(Enabled=True)]
        for filter_disabled in (True,False):
            visited=[]
            syncs=[]
            def get(index):
                visited.append(index)
                return records[index] or False
            result,_ = call('sslAnimationSlots','GetCount',
                            dict(IgnoreDisabled=filter_disabled,Slotted=len(records),GetAliases=lambda:Array(records),GetNthAlias=get,
                                 SyncBackEnd=lambda: syncs.append(1)))
            self.assertEqual(len(syncs), int(filter_disabled))
            self.assertEqual(result,2 if filter_disabled else len(records))
            self.assertEqual(visited,[])


if __name__=='__main__':
    unittest.main()
