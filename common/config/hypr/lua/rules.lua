-- Qt Widgets transparency is supplied by the unmodified Frosted-Glass Kvantum theme.
hl.window_rule({ name = "float-tools", match = { class = "^(pavucontrol|blueman-manager)$" }, float = true, center = true })
hl.window_rule({ name = "picture-in-picture", match = { title = "^([Pp]icture.in.[Pp]icture)$" }, float = true, pin = true })
for _, namespace in ipairs({ "rofi", "waybar", "swaync-control-center", "swaync-notification-window", "logout_dialog" }) do
  hl.layer_rule({ name = "frosted-" .. namespace, match = { namespace = namespace }, blur = true, ignore_alpha = 0 })
end
hl.layer_rule({ name = "frosted-brightness-popup", match = { namespace = "^hyprixe-brightness-popup$" }, blur = true, ignore_alpha = 0 })
hl.layer_rule({ name = "frosted-network", match = { namespace = "^hyprixe-network$" }, blur = true, ignore_alpha = 0 })
hl.layer_rule({ name = "frosted-bluetooth", match = { namespace = "^hyprixe-bluetooth$" }, blur = true, ignore_alpha = 0 })
hl.layer_rule({ name = "frosted-audio", match = { namespace = "^hyprixe-audio$" }, blur = true, ignore_alpha = 0 })
hl.layer_rule({ name = "frosted-power", match = { namespace = "^hyprixe-power$" }, blur = true, ignore_alpha = 0 })
hl.layer_rule({ name = "frosted-calendar", match = { namespace = "^hyprixe-calendar$" }, blur = true, ignore_alpha = 0 })
