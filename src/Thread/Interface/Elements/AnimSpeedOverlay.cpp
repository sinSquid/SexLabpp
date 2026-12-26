#include "AnimSpeedOverlay.h"
#include "Thread/Interface/SceneHUD.h"

namespace Thread::Interface
{
    using UI::DrawTextShadowed;
    using UI::SetWindowFontSize;

    void AnimSpeedOverlay::UpdateStageTimer(float a_duration, float a_timer)
    {
        _stageDuration = a_duration;
        _stageTimer = a_timer;
    }

    void AnimSpeedOverlay::OnSpeedChange(RE::TESQuest* a_quest, float a_delta)
    {
        auto inst = Instance::GetInstance(a_quest);
        if (!inst)
            return;
        const float next = std::clamp(inst->GetAnimationPlaybackSpeed() + a_delta, 0.25f, 3.0f);
        inst->SetAnimationPlaybackSpeed(next);
        Script::DispatchMethodCall(
            Script::GetScriptObject(a_quest, "sslThreadModel"),
            "UpdateBaseSpeed", Script::CallbackPtr{}, static_cast<float>(next));
    }

    void AnimSpeedOverlay::StepSpeed(RE::TESQuest* a_quest, bool a_increase)
    {
        OnSpeedChange(a_quest, a_increase ? 0.25f : -0.25f);
    }

    void AnimSpeedOverlay::Render(SceneHUD& a_hud)
    {
        auto instance = a_hud.GetThreadInstance();
        if (!instance)
            return;
        auto& scale = a_hud.GetScale();

        auto* io = ImGuiMCP::GetIO();
        const float dw = io->DisplaySize.x;
        const float dh = io->DisplaySize.y;

        const float edgeH = scale.Clamp(14.0f, 2.5f, 48.0f, dw);
        const float edgeV = scale.Clamp(16.0f, 1.8f, 32.0f, dh);
        const float zoneW = scale.Px(100.0f);
        const float zoneH = scale.Px(60.0f);
        const float timerH = scale.Px(UI::Theme::Spacing.xs);
        const float gap = scale.Px(UI::Theme::Spacing.sm);

        // Pinned to the bottom-right corner.
        const float winX = dw - zoneW - edgeH;
        const float winY = dh - zoneH - edgeV;

        constexpr auto kFlags =
            ImGuiMCP::ImGuiWindowFlags_NoTitleBar | ImGuiMCP::ImGuiWindowFlags_NoResize |
            ImGuiMCP::ImGuiWindowFlags_NoMove | ImGuiMCP::ImGuiWindowFlags_NoScrollbar |
            ImGuiMCP::ImGuiWindowFlags_AlwaysAutoResize | ImGuiMCP::ImGuiWindowFlags_NoFocusOnAppearing |
            ImGuiMCP::ImGuiWindowFlags_NoNav | ImGuiMCP::ImGuiWindowFlags_NoBringToFrontOnFocus |
            ImGuiMCP::ImGuiWindowFlags_NoBackground;

        ImGuiMCP::SetNextWindowPos(ImGuiMCP::ImVec2{ winX, winY }, ImGuiMCP::ImGuiCond_Always);
        ImGuiMCP::SetNextWindowSize(ImGuiMCP::ImVec2{ zoneW, zoneH }, ImGuiMCP::ImGuiCond_Always);

        if (!ImGuiMCP::Begin("##slpp_AnimSpeed", nullptr, kFlags)) {
            ImGuiMCP::End();
            return;
        }

        SetWindowFontSize(scale.TextPx(UI::Theme::FontSize.overlay));
        const float contentW = ImGuiMCP::GetContentRegionAvail().x;

        // [slower]  value  [faster]
        SKSEMenuFramework::PushFont(UI::Theme::Icon::solidFont);
        const ImGuiMCP::ImVec2 leftIconSize = ImGuiMCP::CalcTextSize(UI::Theme::Icon::anglesLeft);
        const ImGuiMCP::ImVec2 rightIconSize = ImGuiMCP::CalcTextSize(UI::Theme::Icon::anglesRight);
        FontAwesome::Pop();
        const float iconPadding = scale.Px(UI::Theme::Spacing.xxs);
        const float btnW = std::max(scale.Px(20.0f), std::max(leftIconSize.x, rightIconSize.x) + iconPadding * 2.0f);
        const float rowH = std::max(
            std::max(scale.Px(UI::Theme::Spacing.xl), scale.TextPx(UI::Theme::FontSize.overlay) + iconPadding),
            std::max(leftIconSize.y, rightIconSize.y) + iconPadding * 2.0f);
        auto* dl = ImGuiMCP::GetWindowDrawList();
        const ImGuiMCP::ImVec2 rowScreenPos = ImGuiMCP::GetCursorScreenPos();

        if (a_hud.IsFocused()) {
            ImGuiMCP::SetCursorScreenPos(rowScreenPos);
            if (ImGuiMCP::InvisibleButton("##slpp_dec", ImGuiMCP::ImVec2{ btnW, rowH }))
                OnSpeedChange(a_hud.GetLinkedThread(), -0.25f);

            ImGuiMCP::SetCursorScreenPos(ImGuiMCP::ImVec2{ rowScreenPos.x + contentW - btnW, rowScreenPos.y });
            if (ImGuiMCP::InvisibleButton("##slpp_inc", ImGuiMCP::ImVec2{ btnW, rowH }))
                OnSpeedChange(a_hud.GetLinkedThread(), +0.25f);
        }

        const auto speed = instance->GetAnimationPlaybackSpeed();
        const auto* font = ImGuiMCP::GetFont();
        const auto size = ImGuiMCP::GetFontSize();
        if (!_speedText[0] || speed != _displayedSpeed || font != _speedFont || size != _speedFontSize) {
            _displayedSpeed = speed;
            _speedFont = font;
            _speedFontSize = size;
            std::snprintf(_speedText, sizeof(_speedText), "%.2fx", speed);
            _speedSize = ImGuiMCP::CalcTextSize(_speedText);
        }
        const auto& valSz = _speedSize;

        SKSEMenuFramework::PushFont(UI::Theme::Icon::solidFont);
        DrawTextShadowed(dl,
            ImGuiMCP::ImVec2{ rowScreenPos.x + (btnW - leftIconSize.x) * 0.5f, rowScreenPos.y + (rowH - leftIconSize.y) * 0.5f },
            UI::Theme::Color.textSecondary, UI::Theme::Icon::anglesLeft);
        DrawTextShadowed(dl,
            ImGuiMCP::ImVec2{ rowScreenPos.x + contentW - btnW + (btnW - rightIconSize.x) * 0.5f,
                rowScreenPos.y + (rowH - rightIconSize.y) * 0.5f },
            UI::Theme::Color.textSecondary, UI::Theme::Icon::anglesRight);
        FontAwesome::Pop();
        DrawTextShadowed(dl,
            ImGuiMCP::ImVec2{ rowScreenPos.x + (contentW - valSz.x) * 0.5f,
                rowScreenPos.y + (rowH - valSz.y) * 0.5f },
            UI::Theme::Color.textPrimary, _speedText);
        ImGuiMCP::SetCursorScreenPos(rowScreenPos);
        ImGuiMCP::Dummy(ImGuiMCP::ImVec2{ contentW, rowH });

        ImGuiMCP::Dummy(ImGuiMCP::ImVec2{ 0.0f, gap });

        // Stage timer: fills from right toward left as time runs out, hidden when there's no active timer.
        const float dur = _stageDuration;
        const float tmr = _stageTimer;
        if (dur > 0.0f && tmr > 0.0f) {
            const float frac = std::clamp(tmr / dur, 0.0f, 1.0f);
            const float fillW = contentW * frac;
            const ImGuiMCP::ImVec2 barPos = ImGuiMCP::GetCursorScreenPos();

            ImGuiMCP::ImDrawListManager::AddRectFilled(dl,
                barPos, ImGuiMCP::ImVec2{ barPos.x + contentW, barPos.y + timerH },
                UI::Theme::Animation.timerTrack, timerH * 0.5f, 0);
            if (fillW > 0.0f) {
                const float fx = barPos.x + contentW - fillW;
                const auto fillCorners = frac >= 1.0f ? ImGuiMCP::ImDrawFlags_RoundCornersAll : ImGuiMCP::ImDrawFlags_RoundCornersRight;
                UI::DrawRoundedGradientRect(dl,
                    ImGuiMCP::ImVec2{ fx, barPos.y }, ImGuiMCP::ImVec2{ barPos.x + contentW, barPos.y + timerH },
                    UI::Theme::Animation.timerEdge, UI::Theme::Animation.timerCenter, timerH * 0.5f, fillCorners);
            }
            ImGuiMCP::Dummy(ImGuiMCP::ImVec2{ contentW, timerH });
        }

        ImGuiMCP::SetWindowFontScale(1.0f);
        ImGuiMCP::End();
    }
}
