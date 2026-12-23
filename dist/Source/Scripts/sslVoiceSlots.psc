scriptname sslVoiceSlots extends Quest
{
	Script for accessing voice data
}

; Selects matching voice for this actor. Returns saved voice if it exists
String Function SelectVoice(Actor akActor) native global
String Function SelectVoiceByTags(Actor akActor, String asTags) native global
String Function SelectVoiceByTagsA(Actor akActor, String[] asTags) native global

String Function GetSavedVoice(Actor akActor) native global
Function StoreVoice(Actor akActor, String asVoice) native global
Function DeleteVoice(Actor akActor) native global

; *-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-* ;
; ----------------------------------------------------------------------------- ;
;        ██╗███╗   ██╗████████╗███████╗██████╗ ███╗   ██╗ █████╗ ██╗            ;
;        ██║████╗  ██║╚══██╔══╝██╔════╝██╔══██╗████╗  ██║██╔══██╗██║            ;
;        ██║██╔██╗ ██║   ██║   █████╗  ██████╔╝██╔██╗ ██║███████║██║            ;
;        ██║██║╚██╗██║   ██║   ██╔══╝  ██╔══██╗██║╚██╗██║██╔══██║██║            ;
;        ██║██║ ╚████║   ██║   ███████╗██║  ██║██║ ╚████║██║  ██║███████╗       ;
;        ╚═╝╚═╝  ╚═══╝   ╚═╝   ╚══════╝╚═╝  ╚═╝╚═╝  ╚═══╝╚═╝  ╚═╝╚══════╝       ;
; ----------------------------------------------------------------------------- ;
; *-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-*-* ;

String[] Function GetAllVoices(String asRaceKey) native global
String[] Function OrderVoiceSlots(String[] existing, String[] available) native global
Actor[] Function GetAllCachedUniqueActorsSorted(Actor akSecondPriority) native global
String Function SelectVoiceByRace(String asRaceKey) native global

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

string[] Property Registry Hidden
	String[] Function Get()
		SyncBackend()
		Alias[] aliases = GetAliases()
		String[] ret = Utility.CreateStringArray(aliases.Length)
		int i = 0
		int ii = 0
		While (i < aliases.Length)
			sslBaseVoice it = aliases[i] as sslBaseVoice
			If (!it)
				i = aliases.Length
			ElseIf (it.Registered)
				ret[ii] = it.Name
				ii += 1
			EndIf
			i += 1
		EndWhile
		return PapyrusUtil.ClearEmpty(ret)
	EndFunction
EndProperty
int property Slotted hidden
	int Function Get()
		return Registry.Length
	EndFunction
EndProperty
sslBaseVoice[] property Voices hidden
	sslBaseVoice[] function get()
		return GetSlots(1, 128)
	endFunction
endProperty

; On the first sync include any legacy bindings restored from a save.
int _lastBoundVoiceSlot = 2147483647
bool RegisterLock = false

Function AcquireVoiceLock()
	while RegisterLock
		Utility.WaitMenuMode(0.05)
	endWhile
	RegisterLock = true
EndFunction

Function SyncBackend()
	AcquireVoiceLock()
	SyncVoiceAliases(GetAliases())
	RegisterLock = false
EndFunction

Function SyncVoiceAliases(Alias[] aliases)
	String[] names = GetAllVoices("")
	; Size the snapshot for old bindings as well as the currently available IDs.
	int capacity = aliases.Length
	If (_lastBoundVoiceSlot < capacity && names.Length < capacity)
		capacity = names.Length
		If (_lastBoundVoiceSlot >= capacity)
			capacity = _lastBoundVoiceSlot + 1
		EndIf
	EndIf
	String[] existing = Utility.CreateStringArray(capacity)
	int count = 0
	int i = 0
	int lastOccupied = -1
	While (i < aliases.Length && (count < names.Length || i <= _lastBoundVoiceSlot))
		sslBaseVoice slot = aliases[i] as sslBaseVoice
		If (slot && slot.Registered)
			lastOccupied = i
			existing[count] = slot.Registry
			count += 1
		EndIf
		i += 1
	EndWhile
	String[] ordered = OrderVoiceSlots(existing, names)
	count = ordered.Length
	i = 0
	int next = 0
	int highest = -1
	While (i < aliases.Length && (next < count || i <= lastOccupied))
		sslBaseVoice target = aliases[i] as sslBaseVoice
		If (target)
			If (next < count)
				If (target.Registry != ordered[next])
					target.BindBackendVoice(ordered[next])
				EndIf
				highest = i
				next += 1
			ElseIf (target.Registered)
				target.BindBackendVoice("")
			EndIf
		EndIf
		i += 1
	EndWhile
	_lastBoundVoiceSlot = highest
EndFunction

; Libraries
sslSystemConfig property Config hidden
	sslSystemConfig Function Get()
		return SexLabUtil.GetConfig()
	EndFunction
EndProperty
Actor property PlayerRef hidden
	Actor Function Get()
		return Game.GetPlayer()
	EndFunction
EndProperty

; ------------------------------------------------------- ;
; --- Voice Filtering                                 --- ;
; ------------------------------------------------------- ;

sslBaseVoice[] function FilterTaggedVoices(sslBaseVoice[] VoiceList, string[] Tags, bool HasTag = true) global
	if VoiceList.Length < 1
		return VoiceList
	elseIf Tags.Length < 1
		if HasTag
			return sslUtility.VoiceArray(0)
		endIf
		return VoiceList
	endIf
	int i = VoiceList.Length
	bool[] Valid = Utility.CreateBoolArray(i)
	while i
		i -= 1
		Valid[i] = VoiceList[i].HasOneTag(Tags) == HasTag
	endWhile
	; Check results
	if Valid.Find(true) == -1
		return sslUtility.VoiceArray(0) ; No valid animations
	elseIf Valid.Find(false) == -1
		return VoiceList ; All valid animations
	endIf
	; Filter output
	i = VoiceList.Length
	int n = PapyrusUtil.CountBool(Valid, true)
	sslBaseVoice[] Output = sslUtility.VoiceArray(n)
	while i && n
		i -= 1
		if Valid[i]
			n -= 1
			Output[n] = VoiceList[i]
		endIf
	endWhile
	return Output
endFunction

sslBaseVoice[] function GetAllGender(int Gender)
	int limit = Slotted ; Registry synchronizes the bindings.
	Alias[] aliases = GetAliases()
	If (limit > aliases.Length)
		limit = aliases.Length
	EndIf
	bool[] Valid = Utility.CreateBoolArray(limit)
	int i = limit
	while i
		i -= 1
		sslBaseVoice Slot = aliases[i] as sslBaseVoice
		Valid[i] = Slot && Slot.Registered && Slot.Enabled && !Slot.Creature && (Gender == Slot.Gender || Slot.Gender == -1)
	endwhile
	return CollectVoiceSlots(Valid, aliases, limit, Valid.Find(true))
endFunction

sslBaseVoice function PickGender(int Gender = 1)
	sslBaseVoice[] ret = GetAllGender(Gender)
	If (!ret.Length)
		return none
	EndIf
	return ret[Utility.RandomInt(0, ret.Length - 1)]
endFunction

sslBaseVoice function PickVoice(Actor ActorRef)
	String v = SelectVoice(ActorRef)
	If (!v)
		return none
	EndIf
	return GetbyRegistrar(v)

	; COMEBACK: Check what this all does. Might be interesting for native implementation
	; ; Pick a taged voice based on gender and scale
	; ActorBase BaseRef = ActorRef.GetLeveledActorBase()
	; float ActorScale = ActorRef.GetScale()
	; string Tags = "Male"
	; string SuppressTags = ""
	; string[] Filters
	; VoiceType ActorVoice = BaseRef.GetVoiceType()
	; string ActorVoiceString = ""
	; if ActorVoice
	; 	ActorVoiceString = ActorVoice as String
	; 	Log(ActorVoiceString)
	; 	if StringUtil.Find(ActorVoiceString, "Orc") >= 0 || StringUtil.Find(ActorVoiceString, "Brute") >= 0
	; 		Filters = PapyrusUtil.PushString(Filters, "Rough")
	; 	endIf
	; 	if StringUtil.Find(ActorVoiceString, "Toned") >= 0 || StringUtil.Find(ActorVoiceString, "Shrill") >= 0
	; 		Filters = PapyrusUtil.PushString(Filters, "Loud")
	; 	endIf
	; 	if StringUtil.Find(ActorVoiceString, "Sultry") >= 0
	; 		Filters = PapyrusUtil.PushString(Filters, "Excited")
	; 	endIf
	; 	if StringUtil.Find(ActorVoiceString, "Coward") >= 0
	; 		Filters = PapyrusUtil.PushString(Filters, "Quiet")
	; 	endIf
	; endIf
	; if BaseRef.GetSex() == 1
	; 	Tags = "Female"
	; endIf
	; if StringUtil.Find(ActorVoiceString, "Old") >= 0 || StringUtil.Find(ActorVoiceString, "Druk") >= 0 || StringUtil.Find(ActorVoiceString, "Khajiit") >= 0 || StringUtil.Find(ActorVoiceString, "Argonian") >= 0
	; 	SuppressTags = "Young"
	; 	Filters = PapyrusUtil.PushString(Filters, "Old")
	; elseIf StringUtil.Find(ActorVoiceString, "Young") >= 0 || ActorScale < 0.95
	; 	SuppressTags = "Old"
	; 	Filters = PapyrusUtil.PushString(Filters, "Young")
	; else
	; 	SuppressTags += ",Young,Old"
	; endif
	; sslBaseVoice[] VoiceList = GetAllByTags(Tags,SuppressTags)
	
	; sslBaseVoice[] Filtered = FilterTaggedVoices(VoiceList, Filters, true)
	; if Filtered.Length > 0 && VoiceList.Length > Filtered.Length
	; 	Log("Filtered out '"+(VoiceList.Length - Filtered.Length)+"' voices without the tags: "+Filters)
	; 	VoiceList = Filtered
	; endIf
	; if VoiceList && VoiceList.Length > 0
	; 	int i = (Utility.RandomInt(0, (VoiceList.Length - 1)))
	; 	if !IsPlayer && Config.NPCSaveVoice
	; 		SaveVoice(ActorRef, VoiceList[i])
	; 	endIf
	; 	return VoiceList[i]
	; endIf
	; ; Pick a random voice based on gender
	; sslBaseVoice Picked = PickGender(BaseRef.GetSex())
	; ; Save the voice to NPC for reuse, if enabled
	; if Picked && !IsPlayer && Config.NPCSaveVoice
	; 	SaveVoice(ActorRef, Picked)
	; endIf
	; return Picked
endFunction

sslBaseVoice function GetByTags(string Tags, string TagsSuppressed = "", bool RequireAll = true)
	sslBaseVoice[] Found = GetAllByTags(Tags, TagsSuppressed, RequireAll)
	if Found.Length
		return Found[(Utility.RandomInt(0, (Found.Length - 1)))]
	endIf
	return none
endFunction

sslBaseVoice[] function GetAllByTags(string Tags, string TagsSuppressed = "", bool RequireAll = true)
	String[] arg = SexLabUtil.MergeSplitTags(Tags, TagsSuppressed, RequireAll)
	String v = SelectVoiceByTagsA(none, arg)
	If (!v)
		return sslUtility.VoiceArray(0)
	EndIf
	sslBaseVoice[] ret = new sslBaseVoice[1]
	ret[0] = GetbyRegistrar(v)
	return ret
endFunction

sslBaseVoice function PickByRaceKey(string RaceKey)
	String v = SelectVoiceByRace(RaceKey)
	If (!v)
		return none
	EndIf
	return GetbyRegistrar(v)
endFunction

int function FindSaved(Actor ActorRef)
	return FindByRegistrar(GetSaved(ActorRef))
endFunction

sslBaseVoice function GetSaved(Actor ActorRef)
	String v = GetSavedVoice(ActorRef)
	If (!v)
		return none
	EndIf
	return GetbyRegistrar(v)
endFunction

string function GetSavedName(Actor ActorRef)
	If (!ActorRef)
		return "$SSL_Random"
	EndIf
	String v = GetSavedVoice(ActorRef)
	If (!v)
		return "$SSL_Random"
	EndIf
	return v
endFunction

function SaveVoice(Actor ActorRef, sslBaseVoice Saving)
	StoreVoice(ActorRef, Saving.Registry)
endFunction

function ForgetVoice(Actor ActorRef)
	DeleteVoice(ActorRef)
endFunction

bool function HasCustomVoice(Actor ActorRef)
	return GetSavedVoice(ActorRef)
endFunction

; ------------------------------------------------------- ;
; --- Slotting Common                                 --- ;
; ------------------------------------------------------- ;

sslBaseVoice[] function GetList(bool[] Valid)
	sslBaseVoice[] Output
	if Valid.Length == 0
		return Output
	endIf
	int first = Valid.Find(true)
	if first < 0
		return Output
	endIf
	int limit = Slotted
	return CollectVoiceSlots(Valid, GetAliases(), limit, first, true)
endFunction

sslBaseVoice[] function CollectVoiceSlots(bool[] Valid, Alias[] aliases, int limit, int first, bool preserveMask = false)
	sslBaseVoice[] Output
	If (limit > aliases.Length)
		limit = aliases.Length
	EndIf
	if first < 0 || first >= limit
		return Output
	endIf

	int count = 0
	if Valid.Length <= limit
		limit = Valid.Length
		count = PapyrusUtil.CountBool(Valid, true)
	else
		int cursor = first
		while cursor >= 0 && cursor < limit
			count += 1
			cursor = Valid.Find(true, cursor + 1)
		endWhile
	endIf
	if count > 100
		if preserveMask
			Valid = PapyrusUtil.ResizeBoolArray(Valid, limit)
		endIf
		int last = Valid.RFind(true, limit - 1)
		while count > 100
			int removed = Valid.Find(true, Utility.RandomInt(first, last - 1))
			Valid[removed] = false
			count -= 1
			if removed == first
				first = Valid.Find(true, first + 1)
			elseIf removed == last
				last = Valid.RFind(true, last - 1)
			endIf
		endWhile
	endIf

	Output = sslUtility.VoiceArray(count)
	int index = first
	while index >= 0 && index < limit && count > 0
		count -= 1
		Output[count] = aliases[index] as sslBaseVoice
		index = Valid.Find(true, index + 1)
	endWhile
	return Output
endFunction

string[] function GetNames(sslBaseVoice[] SlotList)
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

; ------------------------------------------------------- ;
; --- Registry Access                                     ;
; ------------------------------------------------------- ;

sslBaseVoice function GetBySlot(int index)
	if index < 0 || index >= GetNumAliases()
		return none
	endIf
	return GetNthAlias(index) as sslBaseVoice
endFunction

bool function IsRegistered(string Registrar)
	return FindByRegistrar(Registrar) != -1
endFunction

int function FindByRegistrar(string Registrar)
	if Registrar != ""
		SyncBackend()
		return FindVoiceSlot(GetAliases(), Registrar)
	endIf
	return -1
endFunction

int function FindByName(string FindName)
	return FindByRegistrar(FindName)
endFunction

sslBaseVoice function GetByName(string FindName)
	return GetBySlot(FindByName(FindName))
endFunction

sslBaseVoice function GetbyRegistrar(string Registrar)
	return GetBySlot(FindByRegistrar(Registrar))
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
	int i = Registry.Find(Registrar)
	if i != -1
		return (i / perpage) + 1
	endIf
	return -1
endFunction

string[] function GetSlotNames(int page = 1, int perpage = 125)
	return GetNames(GetSlots(page, perpage))
endfunction

sslBaseVoice[] function GetSlots(int page = 1, int perpage = 125)
	perpage = PapyrusUtil.ClampInt(perpage, 1, 128)
	if page < 1
		return sslUtility.VoiceArray(0)
	endIf
	int limit = Slotted
	if page > (limit + perpage - 1) / perpage
		return sslUtility.VoiceArray(0)
	endIf
	int first = (page - 1) * perpage
	int remaining = PapyrusUtil.ClampInt(limit - first, 0, perpage)
	Alias[] aliases = GetAliases()
	int n = first + remaining
	sslBaseVoice[] PageSlots = sslUtility.VoiceArray(remaining)
	int i = PageSlots.Length
	while i
		i -= 1
		n -= 1
		If (n >= 0 && n < aliases.Length)
			PageSlots[i] = aliases[n] as sslBaseVoice
		EndIf
	endWhile
	return PageSlots
endFunction

string[] function GetNormalSlotNames(bool WithRandom = false)
	int limit = Slotted
	Alias[] aliases = GetAliases()
	If (limit > aliases.Length)
		limit = aliases.Length
	EndIf
	string[] Output = Utility.CreateStringArray(limit + (WithRandom as int))
	int n = 0
	if WithRandom
		Output[0] = "$SSL_Random"
		n = 1
	endIf
	int i = 0
	while i < limit
		sslBaseVoice Voice = aliases[i] as sslBaseVoice
		if Voice && !Voice.Creature
			Output[n] = Voice.Name
			n += 1
		endIf
		i += 1
	endWhile
	if n < Output.Length
		return Utility.ResizeStringArray(Output, n)
	endIf
	return Output
endFunction

int function GetCount(int flag = 0) ; 0 = all, 1 = normal, -1 = creatures
	if flag == 0
		return Slotted
	endIf
	int i = Slotted
	Alias[] aliases = GetAliases()
	int count
	If (i > aliases.Length)
		i = aliases.Length
	EndIf
	while i
		i -= 1
		sslBaseVoice Voice = aliases[i] as sslBaseVoice
		if Voice
			count += (Voice.Creature == (flag == -1)) as int
		endIf
	endWhile
	return count
endFunction

; ------------------------------------------------------- ;
; --- Object Registration                                 ;
; ------------------------------------------------------- ;

int Function FindVoiceSlot(Alias[] aliases, String registrar)
	int i = 0
	While (i < aliases.Length)
		sslBaseVoice slot = aliases[i] as sslBaseVoice
		If (slot && slot.Registry == registrar)
			return i
		EndIf
		i += 1
	EndWhile
	return -1
EndFunction

int Function FindEmpty()
	SyncBackend()
	return FindVoiceSlot(GetAliases(), "")
EndFunction

int function Register(string Registrar)
	If (Registrar == "")
		return -1
	EndIf
	AcquireVoiceLock()
	Alias[] aliases = GetAliases()
	SyncVoiceAliases(aliases)
	int id = FindVoiceSlot(aliases, "")
	If (id >= 0)
		If (FindVoiceSlot(aliases, Registrar) < 0 && sslBaseVoice.InitializeVoiceObject(Registrar))
			sslBaseVoice slot = aliases[id] as sslBaseVoice
			slot.BindBackendVoice(Registrar)
			If (id > _lastBoundVoiceSlot)
				_lastBoundVoiceSlot = id
			EndIf
		Else
			id = -1
		EndIf
	EndIf
	RegisterLock = false
	return id
endFunction

sslBaseVoice function RegisterVoice(string Registrar, Form CallbackForm = none, ReferenceAlias CallbackAlias = none)
	; Return existing Voice
	if Registrar == "" || FindByRegistrar(Registrar) != -1
		return GetbyRegistrar(Registrar)
	endIf
	; Get free Voice slot
	int id = Register(Registrar)
	sslBaseVoice Slot = GetBySlot(id)
	if id != -1 && Slot != none
		sslBaseVoice.SetEnabled(Registrar, true)
		sslObjectFactory.SendCallback(Registrar, id, CallbackForm, CallbackAlias)
	endIf
	return Slot
endFunction

function RegisterSlots()
endFunction

bool function UnregisterVoice(string Registrar)
	return false
endFunction

; ------------------------------------------------------- ;
; --- System Use Only                                 --- ;
; ------------------------------------------------------- ;

function Setup()
endFunction

function Log(string msg)
	sslLog.Log(msg)
endFunction

bool function TestSlots()
	return true
endFunction
