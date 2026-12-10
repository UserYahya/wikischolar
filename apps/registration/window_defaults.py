"""The messages the public sees when the registration form is closed, until an admin writes their own
(Dashboard -> Registration window). Same small HTML the editor makes; {opens} / {closes} are filled in, and {opens_bn} / {closes_bn} in Bangla."""

DEFAULT_BEFORE = (
    '<h2 style="text-align: center">Registration opens soon</h2>'
    '<p style="text-align: center">WikiScholar 2027 registration opens on <strong>{opens}</strong>. '
    'Please come back then.</p>'
    '<p style="text-align: center" lang="bn">উইকিস্কলার ২০২৭ নিবন্ধন শুরু হবে <strong>{opens_bn}</strong>। '
    'তখন আবার আসুন।</p>'
)

DEFAULT_AFTER = (
    '<h2 style="text-align: center">Registration has closed</h2>'
    '<p style="text-align: center">WikiScholar 2027 registration closed on <strong>{closes}</strong>. '
    'Thank you to everyone who registered.</p>'
    '<p style="text-align: center" lang="bn">উইকিস্কলার ২০২৭ নিবন্ধন <strong>{closes_bn}</strong> তারিখে বন্ধ হয়েছে। '
    'যারা নিবন্ধন করেছ, সবাইকে ধন্যবাদ।</p>'
)
