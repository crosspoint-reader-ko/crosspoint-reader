#pragma once
namespace BoardConfig {
struct ViewableInsets {
  int top, right, bottom, left;
};
inline constexpr struct {
  ViewableInsets viewableInsets;
  int headerOffsetY = 0;
  int cornerRadius = 0;
  int bottomCornerRadius = 0;
  int statusBarOffsetY = 0;
} ACTIVE{{0, 0, 0, 0}};
}  // namespace BoardConfig
