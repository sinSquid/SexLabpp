scriptname sslActorCumEffect extends ActiveMagicEffect
{
	Script to control duration of the default cum effect spell
}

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

sslActorLibrary Property ActorLib Auto

; Game time (in days) at the last update. The timer adds up the game time that passed between two updates,
; each piece turned into seconds at the timescale it passed at. Waiting, sleeping and time spent away all
; count. Comparing two readings of SexLabUtil.GetCurrentGameRealTime() instead divides the whole game time
; by the current timescale, so every change of timescale moved the timer by hours
float _lastGameTime
GlobalVariable _timeScaleGlobal

Event OnEffectStart(Actor TargetRef, Actor CasterRef)
	If (!ActorLib)
		return
	EndIf
	sslLog.Log("sslActorCumEffect: OnEffectStart()" + TargetRef)
	_lastGameTime = Utility.GetCurrentGameTime()
	RegisterForUpdate(3.0)
EndEvent

Event OnCellAttach()
	If (!ActorLib)
		return
	EndIf
	sslLog.Log("sslActorCumEffect: OnCellAttach()" + GetTargetActor())
	RegisterForUpdate(3.0)
EndEvent

Event OnCellDetach()
	sslLog.Log("sslActorCumEffect: OnCellDetach()" + GetTargetActor())
	UnregisterForUpdate()
EndEvent

Event OnUpdate()
	If (!ActorLib)
		UnregisterForUpdate()
		return
	EndIf
	Actor targetRef = GetTargetActor()
	int token = sslActorLibrary.TryBeginFxMutation(targetRef)
	If (token == 0)
		; Keep the last timestamp so the next tick still counts this interval.
		return
	EndIf
	UpdateTrackedFx(targetRef)
	sslActorLibrary.EndFxMutation(targetRef, token)
EndEvent

Function UpdateTrackedFx(Actor targetRef)
	If (targetRef.IsSwimming() && sslSystemConfig.GetSettingBool("bSwimmingCleans"))
		ActorLib.RemoveCumFxLocked(targetRef, ActorLib.FX_ALL)
		return
	EndIf
	float now = Utility.GetCurrentGameTime()
	float last = _lastGameTime
	_lastGameTime = now
	int[] appliedTypes = StorageUtil.IntListToArray(targetRef, ActorLib.APPLIED_TEXTURE_LIST)
	If (appliedTypes.Length == 0)
		return
	EndIf
	If (!_timeScaleGlobal)
		_timeScaleGlobal = Game.GetFormFromFile(0x3A, "Skyrim.esm") as GlobalVariable
	EndIf
	float timescale = 1.0
	If (_timeScaleGlobal)
		timescale = _timeScaleGlobal.GetValue()
		If (timescale < 1.0)
			timescale = 1.0
		EndIf
	EndIf
	float durationLimit = sslSystemConfig.GetSettingFlt("fCumTimer")
	int i = 0
	While (i < appliedTypes.Length)
		int appliedType = appliedTypes[i]
		float appliedDuration = AccumulateAppliedSeconds(targetRef, appliedType, now, last, timescale)
		If (appliedDuration > durationLimit)
			ActorLib.RemoveCumFxLocked(targetRef, appliedType)
		EndIf
		i += 1
	EndWhile
EndFunction

float Function AccumulateAppliedSeconds(Actor akTarget, int aiType, float afNow, float afLast, float afTimescale)
	String secondsKey = ActorLib.APPLIED_SECONDS_PREFIX + aiType
	String legacyKey = ActorLib.LAST_APPLIED_TIME_PREFIX + aiType
	String checkpointKey = ActorLib.LAST_COUNTED_GAME_TIME_PREFIX + aiType
	If (!StorageUtil.HasFloatValue(akTarget, secondsKey) && StorageUtil.HasFloatValue(akTarget, legacyKey))
		; Old saves store game time divided by the last known timescale. Use the
		; current timescale for the one-time conversion, then use interval timing.
		float age = (afNow / afTimescale) * 86400.0 - StorageUtil.GetFloatValue(akTarget, legacyKey)
		If (age < 0.0)
			age = 0.0
		EndIf
		StorageUtil.SetFloatValue(akTarget, checkpointKey, afNow)
		return StorageUtil.SetFloatValue(akTarget, secondsKey, age)
	EndIf

	; Several magic effect instances can share this layer. Count each interval once.
	float checkpoint = StorageUtil.GetFloatValue(akTarget, checkpointKey, -1.0)
	If (checkpoint < 0.0)
		float appliedAt = StorageUtil.GetFloatValue(akTarget, ActorLib.APPLIED_GAME_TIME_PREFIX + aiType, afLast)
		checkpoint = afLast
		If (appliedAt > checkpoint)
			checkpoint = appliedAt
		EndIf
		If (checkpoint <= 0.0)
			checkpoint = afNow
		EndIf
	EndIf
	StorageUtil.SetFloatValue(akTarget, checkpointKey, afNow)
	If (afNow <= checkpoint)
		return StorageUtil.GetFloatValue(akTarget, secondsKey)
	EndIf
	return StorageUtil.AdjustFloatValue(akTarget, secondsKey, (afNow - checkpoint) * 86400.0 / afTimescale)
EndFunction
