scriptname sslAnimationSlots extends Quest
{
  Legacy Animation Registry Base Script
  Use SexLabRegistry.psc instead
}

; *-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-* ;
; ----------------------------------------------------------------------------- ;
;               ██╗     ███████╗ ██████╗  █████╗  ██████╗██╗   ██╗              ;
;               ██║     ██╔════╝██╔════╝ ██╔══██╗██╔════╝╚██╗ ██╔╝              ;
;               ██║     █████╗  ██║  ███╗███████║██║      ╚████╔╝               ;
;               ██║     ██╔══╝  ██║   ██║██╔══██║██║       ╚██╔╝                ;
;               ███████╗███████╗╚██████╔╝██║  ██║╚██████╗   ██║                 ;
;               ╚══════╝╚══════╝ ╚═════╝ ╚═╝  ╚═╝ ╚═════╝   ╚═╝                 ;
; ----------------------------------------------------------------------------- ;
; *-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-* ;

; aiReturnSize: Upper bound array size. 0 to uncap
; aiOnlyCreatures: 0 - Only non creature, 1 - Only creatures, else: either
; asPackage: The package id to filter by
String[] Function CreateProxyArray(int aiReturnSize, int aiOnlyCreatures, String asTags = "", String asPackage = "") native global
String[] Function GetAllPackages() native global

String[] _proxyid
int property Slotted Hidden
  int Function Get()
    return _proxyid.Length
  EndFunction
  Function Set(int aSet)
  EndFunction
EndProperty

Actor Property PlayerRef Hidden
  Actor Function Get()
    return Game.GetPlayer()
  EndFunction
  Function Set(Actor aSet)
  EndFunction
EndProperty
sslSystemConfig property Config Hidden
  sslSystemConfig Function Get()
    return Game.GetFormFromFile(0xD62, "SexLab.esm") as sslSystemConfig
  EndFunction
  Function Set(sslSystemConfig aSet)
  EndFunction
EndProperty
sslActorLibrary property ActorLib Hidden
  sslActorLibrary Function Get()
    return Game.GetFormFromFile(0xD62, "SexLab.esm") as sslActorLibrary
  EndFunction
  Function Set(sslActorLibrary aSet)
  EndFunction
EndProperty
sslThreadLibrary property ThreadLib Hidden
  sslThreadLibrary Function Get()
    return Game.GetFormFromFile(0xD62, "SexLab.esm") as sslThreadLibrary
  EndFunction
  Function Set(sslThreadLibrary aSet)
  EndFunction
EndProperty

; ------------------------------------------------------- ;
; --- Animation Filtering                             --- ;
; ------------------------------------------------------- ;

String[] Function GetByTagsImpl(int aiActorCount, String[] asTags) native
String[] Function GetByTypeImpl(int aiActorCount, int aiMales, int aiFemales, String[] asTags) native
String[] Function PickByActorsImpl(Actor[] akActors, String[] asTags) native
int[] Function FindProxyIndices(String[] asProxies, String[] asScenes, int aiLimit) global native

Function SyncBackEnd()
  Alias[] aliases = GetAliases()
  If (!aliases.Length)
    _proxyid = Utility.CreateStringArray(0)
    return
  EndIf
  _proxyid = CreateProxyArray(aliases.Length, GetCrtSpecifier())
  int i = 0
  While (i < _proxyid.Length)
    sslBaseAnimation anim = aliases[i] as sslBaseAnimation
    If (anim)
      anim.Registry = _proxyid[i]
    EndIf
    i += 1
  EndWhile
EndFunction

sslBaseAnimation Function GetSetAnimation(String asScene)
  SyncBackEnd()
  If (!_proxyid.Length)
    return none
  EndIf
  int where = _proxyid.Find(asScene)
  If (where > -1)
    return GetNthAlias(where) as sslBaseAnimation
  EndIf
  ; Randomize to minimize chance of replacing the same index over and over again (without caching)
  int i = Utility.RandomInt(0, _proxyid.Length - 1)
  sslBaseAnimation ret = GetNthAlias(i) as sslBaseAnimation
  If (!ret)
    return none
  EndIf
  _proxyid[i] = asScene
  ret.Registry = asScene
  return ret
EndFunction

sslBaseAnimation[] Function AsBaseAnimation(String[] asSceneIDs)
  return AsLimitedBaseAnimation(asSceneIDs, 128)
EndFunction

sslBaseAnimation[] Function AsLimitedBaseAnimation(String[] asSceneIDs, int aiLimit)
  If (aiLimit <= 0 || !asSceneIDs.Length)
    return sslUtility.AnimationArray(0)
  EndIf
  SyncBackEnd()
  int[] indices = FindProxyIndices(_proxyid, asSceneIDs, PapyrusUtil.ClampInt(aiLimit, 0, 128))
  sslBaseAnimation[] ret = sslUtility.AnimationArray(indices.Length)
  int i = 0
  While (i < ret.Length)
    ret[i] = GetNthAlias(indices[i]) as sslBaseAnimation
    i += 1
  EndWhile
  return ret
EndFunction

sslBaseAnimation[] Function GetByTags(int ActorCount, string Tags, string TagsSuppressed = "", bool RequireAll = true)
  return AsBaseAnimation(GetByTagsImpl(ActorCount, SexLabUtil.MergeSplitTags(Tags, TagsSuppressed, RequireAll)))
EndFunction

sslBaseAnimation[] function GetByCommonTags(int ActorCount, string CommonTags, string Tags, string TagsSuppressed = "", bool RequireAll = true)
  String[] common = PapyrusUtil.ClearEmpty(PapyrusUtil.StringSplit(CommonTags, ","))
  String[] tags_ = PapyrusUtil.MergeStringArray(common, SexLabUtil.MergeSplitTags(Tags, TagsSuppressed, RequireAll), true)
  return AsBaseAnimation(GetByTagsImpl(ActorCount, tags_))
endFunction

; NOTE: StageCount is ignored as its no longer applicable to the new scene graph system
sslBaseAnimation[] function GetByType(int ActorCount, int Males = -1, int Females = -1, int StageCount = -1, bool Aggressive = false, bool Sexual = true)
  String[] tags = new String[2]
  tags[0] = "Forced"
  tags[1] = "LeadIn"
  If (!Aggressive)
    tags[0] = "-Forced"
  EndIf
  If (Sexual)
    tags[1] = "-LeadIn"
  Else
    tags[1] = "LeadIn"
  EndIf
  return AsBaseAnimation(GetByTypeImpl(ActorCount, Males, Females, PapyrusUtil.ClearEmpty(tags)))
endFunction

sslBaseAnimation[] function PickByActors(Actor[] Positions, int Limit = 64, bool Aggressive = false)
  If (Limit <= 0)
    return sslUtility.AnimationArray(0)
  EndIf
  String[] tags = new String[1]
  If (Aggressive)
    tags[0] = "Forced"
  Else
    tags[0] = "-Forced"
  EndIf
  return AsLimitedBaseAnimation(PickByActorsImpl(Positions, tags), Limit)
endFunction

sslBaseAnimation[] function GetByDefault(int Males, int Females, bool IsAggressive = false, bool UsingBed = false, bool RestrictAggressive = true)
  return GetByDefaultTags(Males, Females, IsAggressive, UsingBed, RestrictAggressive, "")
endFunction

sslBaseAnimation[] function GetByDefaultTags(int Males, int Females, bool IsAggressive = false, bool UsingBed = false, bool RestrictAggressive = true, string Tags, string TagsSuppressed = "", bool RequireAll = true)
  If (Males < 0 || Females < 0 || Males + Females == 0)
    ; Will throw a error on the log with the same format as other errors :shrug:
    return GetByType(-1)
  EndIf
  String[] tags_ = SexLabUtil.MergeSplitTags(Tags, TagsSuppressed, RequireAll)
  If (IsAggressive && !RestrictAggressive)
    tags_ = PapyrusUtil.PushString(tags_, "Forced")
  ElseIf(RestrictAggressive)
    tags_ = PapyrusUtil.PushString(tags_, "-Forced")
  EndIf
  If (UsingBed)
    tags_ = ExcludeDefaultTag(tags_, "Furniture")
    tags_ = ExcludeDefaultTag(tags_, "Standing")
  Else
    tags_ = ExcludeDefaultTag(tags_, "BedOnly")
  EndIf
  return AsBaseAnimation(GetByTypeImpl(Males + Females, Males, Females, PapyrusUtil.ClearEmpty(tags_)))
EndFunction

String[] Function ExcludeDefaultTag(String[] akTags, String asTag)
  String optional = "~" + asTag
  String excluded = "-" + asTag
  bool found = false
  int i = 0
  While (i < akTags.Length)
    String item = akTags[i]
    If (item == asTag || item == optional || item == excluded)
      If (found)
        akTags[i] = "" ; GetByDefaultTags clears empty entries before the native query.
      Else
        akTags[i] = excluded
        found = true
      EndIf
    EndIf
    i += 1
  EndWhile
  If (!found)
    return PapyrusUtil.PushString(akTags, excluded)
  EndIf
  return akTags
EndFunction

; ------------------------------------------------------- ;
; --- Registry Access                                     ;
; ------------------------------------------------------- ;

sslBaseAnimation Function GetBySlot(int index)
  SyncBackEnd()
  return GetBySlotSynced(index)
EndFunction

; Internal lookup after the caller has synchronized the proxy registry.
sslBaseAnimation Function GetBySlotSynced(int index)
  Alias[] aliases = GetAliases()
  If (index < 0 || aliases.Length <= index)
    return none
  EndIf
  return aliases[index] as sslBaseAnimation
EndFunction

sslBaseAnimation function GetByName(string FindName)
  return GetBySlotSynced(FindByName(FindName))
endFunction

sslBaseAnimation function GetbyRegistrar(string Registrar)
  return GetBySlotSynced(FindByRegistrar(Registrar))
endFunction

int function FindByRegistrar(string Registrar)
  SyncBackEnd()
  return _proxyid.Find(Registrar)
endFunction

int function FindByName(string FindName)
  SyncBackEnd()
  Alias[] aliases = GetAliases()
  int i = 0
  While (i < aliases.Length)
    sslBaseAnimation item = aliases[i] as sslBaseAnimation
    If (item && item.Name == FindName)
      return i
    EndIf
    i += 1
  EndWhile
  return -1
endFunction

bool function IsRegistered(string Registrar)
  return FindByRegistrar(Registrar) != -1
endFunction

; ------------------------------------------------------- ;
; --- Object Utilities                                --- ;
; ------------------------------------------------------- ;

sslBaseAnimation[] function GetList(bool[] Valid)
  sslBaseAnimation[] Output
  If (!Valid.Length || Valid.Find(true) < 0)
    return Output
  EndIf
  SyncBackEnd()
  int limit = Slotted
  If (limit > Valid.Length)
    limit = Valid.Length
  EndIf
  int first = Valid.Find(true)
  If (first >= limit)
    return Output
  EndIf
  Alias[] aliases = GetAliases()
  int count = 0
  int cursor = first
  While (cursor >= 0 && cursor < limit)
    If (aliases[cursor] as sslBaseAnimation)
      count += 1
    Else
      Valid[cursor] = false
    EndIf
    cursor = Valid.Find(true, cursor + 1)
  EndWhile
  first = Valid.Find(true)
  While (count > 125)
    int last = Valid.RFind(true, limit - 1)
    int removed = Valid.Find(true, Utility.RandomInt(first, last))
    Valid[removed] = false
    count -= 1
    If (removed == first)
      first = Valid.Find(true, first + 1)
    EndIf
  EndWhile
  Output = sslUtility.AnimationArray(count)
  While (first >= 0 && first < limit && count > 0)
    count -= 1
    Output[count] = aliases[first] as sslBaseAnimation
    first = Valid.Find(true, first + 1)
  EndWhile
  return Output
endFunction

string[] function GetNames(sslBaseAnimation[] SlotList)
  int i = SlotList.Length
  string[] Names = Utility.CreateStringArray(i)
  while i
    i -= 1
    if SlotList[i]
      Names[i] = SlotList[i].Name
    endIf
  endWhile
  if Names.Find("") != -1
    Names = PapyrusUtil.RemoveString(Names, "")
  endIf
  return Names
endFunction

int function CountTag(sslBaseAnimation[] Anims, string Tags)
  string[] Checking = PapyrusUtil.ClearEmpty(PapyrusUtil.StringSplit(Tags))
  if Checking.Length == 0
    return 0
  endIf
  int count
  int i = Anims.Length
  while i
    i -= 1
    count += Anims[i].HasOneTag(Checking) as int
  endWhile
  return count
endFunction

int function GetCount(bool IgnoreDisabled = true)
  if !IgnoreDisabled
    return Slotted
  endIf
  SyncBackEnd()
  int Count
  Alias[] aliases = GetAliases()
  int i = Slotted
  If (i > aliases.Length)
    i = aliases.Length
  EndIf
  while i
    i -= 1
    sslBaseAnimation slot = aliases[i] as sslBaseAnimation
    if slot && slot.Enabled
      Count += 1
    endIf
  endWhile
  return Count
endFunction

int function FindFirstTagged(string Tags, bool IgnoreDisabled = true, bool Reverse = false)
  string[] Checking = PapyrusUtil.ClearEmpty(PapyrusUtil.StringSplit(Tags))
  if Checking.Length == 0
    return -1
  endIf
  SyncBackEnd()
  int count
  Alias[] aliases = GetAliases()
  int slotCount = Slotted
  If (slotCount > aliases.Length)
    slotCount = aliases.Length
  EndIf
  int i = 0
  if !Reverse 
    i = slotCount
  endIf
  while (i && !Reverse) || (Reverse && i < slotCount)
    if !Reverse 
      i -= 1
    endIf
    sslBaseAnimation tmp = aliases[i] as sslBaseAnimation
    if tmp
      if ((tmp.Enabled || !IgnoreDisabled) && tmp.HasAllTag(Checking))
        return i
      endIf
    endIf
    if Reverse 
      i += 1
    endIf
  endWhile
  return -1
endFunction

int function CountTagUsage(string Tags, bool IgnoreDisabled = true)
  string[] Checking = PapyrusUtil.ClearEmpty(PapyrusUtil.StringSplit(Tags))
  if Checking.Length == 0
    return 0
  endIf
  SyncBackEnd()
  int count
  Alias[] aliases = GetAliases()
  int i = Slotted
  If (i > aliases.Length)
    i = aliases.Length
  EndIf
  while i
    i -= 1
    sslBaseAnimation tmp = aliases[i] as sslBaseAnimation
    if tmp
      count += ((tmp.Enabled || !IgnoreDisabled) && tmp.HasAllTag(Checking)) as int
    endIf
  endWhile
  return count
endfunction

string[] function GetAllTags(int ActorCount = -1, bool IgnoreDisabled = true)
  SyncBackEnd()
  Alias[] aliases = GetAliases()
  int limit = Slotted
  If (limit > aliases.Length)
    limit = aliases.Length
  EndIf
  string[] Output = CollectSlotTags(aliases, 0, limit, ActorCount, IgnoreDisabled)
  return PapyrusUtil.RemoveString(PapyrusUtil.SortStringArray(Output), "")
endFunction

; Merge small runs in descending slot order to avoid recopying the full prefix per slot.
string[] function CollectSlotTags(Alias[] aliases, int first, int last, int ActorCount, bool IgnoreDisabled)
  if last - first > 16
    int middle = first + ((last - first) / 2)
    string[] upper = CollectSlotTags(aliases, middle, last, ActorCount, IgnoreDisabled)
    string[] lower = CollectSlotTags(aliases, first, middle, ActorCount, IgnoreDisabled)
    if !upper.Length
      return lower
    elseif !lower.Length
      return upper
    endIf
    return PapyrusUtil.MergeStringArray(upper, lower, true)
  endIf
  string[] Output
  while last > first
    last -= 1
    sslBaseAnimation tmp = aliases[last] as sslBaseAnimation
    if tmp && (!IgnoreDisabled || tmp.Enabled) && (ActorCount == -1 || tmp.PositionCount == ActorCount)
      Output = PapyrusUtil.MergeStringArray(Output, tmp.GetRawTags(), true)
    endIf
  endwhile
  return Output
endFunction

; ------------------------------------------------------- ;
; --- Cached Tag Search                                   ;
; ------------------------------------------------------- ;

function ClearAnimCache()
endFunction
bool function ValidateCache()
  return true
endFunction
bool function IsCached(string CacheName)
  return false
endFunction
sslBaseAnimation[] function CheckCache(string CacheName)
  sslBaseAnimation[] Output
  return Output
endFunction
function CacheAnims(string CacheName, sslBaseAnimation[] Anims)
endFunction
sslBaseAnimation[] function GetCacheSlot(int i)
  sslBaseAnimation[] ret
  return ret
endFunction
int function OldestCache()
  return 0
endFunction
function InvalidateByAnimation(sslBaseAnimation removing)
endFunction
function InvalidateByTags(string Tags)
endFunction
function InvalidateBySlot(int i)
endFunction
string function CacheInfo(int i)
  return ""
endfunction
function OutputCacheLog()
endFunction

; ------------------------------------------------------- ;
; --- Object MCM Pagination                               ;
; ------------------------------------------------------- ;

int function PageCount(int perpage = 125)
  perpage = PapyrusUtil.ClampInt(perpage, 1, 128)
  return (Slotted + perpage - 1) / perpage
endFunction

int function FindPage(string Registrar, int perpage = 125)
  perpage = PapyrusUtil.ClampInt(perpage, 1, 128)
  int i = FindByRegistrar(Registrar)
  if i != -1
    return ((i as float / perpage as float) as int) + 1
  endIf
  return -1
endFunction

string[] function GetSlotNames(int page = 1, int perpage = 125)
  return GetNames(GetSlots(page, perpage))
endfunction

sslBaseAnimation[] function GetSlots(int page = 1, int perpage = 125)
  SyncBackEnd()
  perpage = PapyrusUtil.ClampInt(perpage, 1, 128)
  if page > PageCount(perpage) || page < 1
    return sslUtility.AnimationArray(0)
  endIf
  int first = (page - 1) * perpage
  int remaining = PapyrusUtil.ClampInt(Slotted - first, 0, perpage)
  Alias[] aliases = GetAliases()
  int n = first + remaining
  sslBaseAnimation[] PageSlots = sslUtility.AnimationArray(remaining)
  int i = PageSlots.Length
  while i
    i -= 1
    n -= 1
    sslBaseanimation tmp
    If (n >= 0 && n < aliases.Length)
      tmp = aliases[n] as sslBaseAnimation
    EndIf
    if tmp
      PageSlots[i] = tmp
    endIf
  endWhile
  return PageSlots
endFunction

; ------------------------------------------------------- ;
; --- Object Registration                                 ;
; ------------------------------------------------------- ;

function RegisterSlots()
endFunction
int function Register(string Registrar)
  return -1
endFunction
sslBaseAnimation function RegisterAnimation(string Registrar, Form CallbackForm = none, ReferenceAlias CallbackAlias = none)
  return none
endFunction
bool function UnregisterAnimation(string Registrar)
  return false
endFunction
bool function IsSuppressed(string Registrar)
  return false
endFunction
function NeverRegister(string Registrar)
endFunction
function AllowRegister(string Registrar)
endFunction
int function ClearSuppressed()
  return 0
endFunction
int function GetDisabledCount()
  return 0
endFunction
int function GetSuppressedCount()
  return 0
endFunction
int function SuppressDisabled()
  return 0
endFunction
string[] function GetSuppressedList()
  return Utility.CreateStringArray(0)
endFunction
function PreloadCategoryLoaders()
endFunction

; ------------------------------------------------------- ;
; --- System Use Only                                 --- ;
; ------------------------------------------------------- ;

string property JLoaders Hidden
  String Function Get()
    String ret = "../SexLab/Animations/"
    if self == Config.CreatureSlots
      ret += "Creatures/"
    endIf
    return ret
  EndFunction
  Function Set(String aSet)
  EndFunction
EndProperty

Event OnInit()
EndEvent

int Function GetCrtSpecifier()
  return 0
EndFunction
function Setup()
endFunction

string property CacheID Hidden
  String Function Get()
    if self != Config.CreatureSlots
      return "SexLab.AnimationTags"
    Else
      return "SexLab.CreatureTags"
    endIf
  EndFunction
  Function Set(String aSet)
  EndFunction
EndProperty

string[] function GetTagCache(bool IgnoreCache = false)
  return Utility.CreateStringArray(0)
endFunction
bool function HasTagCache(string Tag ,bool IgnoreCache = false)
  return false
endFunction
function ClearTagCache()
endFunction
function DoCache()
endFunction

function Log(string msg)
  sslLog.Log(msg)
endFunction

bool function TestSlots()
  return true
endFunction

; ------------------------------------------------------- ;
; --- Legacy Use Only                                 --- ;
; ------------------------------------------------------- ;

sslBaseAnimation[] function RemoveTagged(sslBaseAnimation[] Anims, string Tags)
  return sslUtility.FilterTaggedAnimations(Anims, PapyrusUtil.StringSplit(Tags), false)
endFunction
sslBaseAnimation[] function MergeLists(sslBaseAnimation[] List1, sslBaseAnimation[] List2)
  return sslUtility.MergeAnimationLists(List1, List2)
endFunction
bool[] function FindTagged(sslBaseAnimation[] Anims, string Tags)
  return sslUtility.FindTaggedAnimations(Anims, PapyrusUtil.StringSplit(Tags))
endFunction
