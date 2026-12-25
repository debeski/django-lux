"""Profile photos: upright, small, and without the data a phone hides in them."""
import io
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image, ImageCms

from dlux.forms.users import UserProfileEditForm
from dlux.translations import get_strings

ORIENTATION, GPS_IFD = 0x0112, 0x8825
XMP = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:Description exif:GPSLatitude="32,53N"/></x:xmpmeta>'


def _photo(fmt='JPEG', size=(800, 600), *, orientation=None, color=(200, 30, 30), mode='RGB', **options):
    """A picture with a position in EXIF and XMP. Its top left quarter is green."""
    image = Image.new(mode, size, color)
    image.paste((0, 160, 0) + ((255,) if mode == 'RGBA' else ()), (0, 0, size[0] // 2, size[1] // 2))
    exif = Image.Exif()
    if orientation:
        exif[ORIENTATION] = orientation
    exif.get_ifd(GPS_IFD).update({1: 'N', 2: (32.0, 53.0, 0.0), 3: 'E', 4: (13.0, 11.0, 0.0)})
    buffer = io.BytesIO()
    image.save(buffer, fmt, exif=exif, **({'xmp': XMP} if fmt in ('JPEG', 'WEBP') else {}), **options)
    return buffer.getvalue()


class ProfilePhotoTests(TestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.user = get_user_model().objects.create_user('photo', 'photo@example.com', 'pass12345', first_name='Photo')

    def _form(self, *, data=None, **files):
        fields = {'username': 'photo', 'first_name': 'Photo', 'last_name': '', 'email': 'photo@example.com', 'phone': ''}
        user = get_user_model().objects.get(pk=self.user.pk)
        return UserProfileEditForm({**fields, **(data or {})}, files, instance=user, user=user)

    def _upload(self, content, name, content_type='image/jpeg'):
        form = self._form(profile_picture=SimpleUploadedFile(name, content, content_type=content_type))
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        return self._stored()

    def _stored(self):
        profile = type(self.user.profile).all_objects.get(user=self.user)
        self.assertTrue(profile.profile_picture)
        with profile.profile_picture.open('rb') as handle:
            raw = handle.read()
        image = Image.open(io.BytesIO(raw))
        image.load()
        return image, raw, profile.profile_picture.name

    def _assert_nothing_hidden(self, image, raw):
        self.assertEqual(dict(image.getexif()), {})
        self.assertNotIn('xmp', image.info)
        for mark in (b'GPSLatitude', b'EXIF', b'Exif'):
            self.assertNotIn(mark, raw)

    def test_a_photo_held_upright_is_stored_upright(self):
        # 6 is how a phone held upright writes its sideways sensor picture.
        image, raw, name = self._upload(_photo(size=(4000, 3000), orientation=6), 'IMG_2041.jpg')
        self.assertEqual((image.format, image.size), ('WEBP', (225, 300)))
        # Turned a quarter clockwise, the green corner moves to the top right.
        self.assertGreater(image.getpixel((200, 20))[1], 120)
        self.assertLess(image.getpixel((20, 20))[1], 100)
        self.assertTrue(name.endswith('.webp'), name)
        self._assert_nothing_hidden(image, raw)

    def test_a_phone_photo_with_an_hdr_picture_is_stored_upright(self):
        main, extra = (Image.open(io.BytesIO(_photo(size=size, orientation=6))) for size in ((4000, 3000), (2000, 1500)))
        buffer = io.BytesIO()
        main.save(buffer, 'MPO', save_all=True, append_images=[extra], exif=main.getexif())
        image, raw, _name = self._upload(buffer.getvalue(), 'IMG_2042.jpg')
        self.assertEqual((image.format, image.size), ('WEBP', (225, 300)))
        self._assert_nothing_hidden(image, raw)

    def test_a_webp_upload_is_redrawn_like_the_others(self):
        image, raw, _name = self._upload(_photo('WEBP'), 'me.webp', 'image/webp')
        self.assertEqual((image.format, image.size), ('WEBP', (300, 225)))
        self._assert_nothing_hidden(image, raw)

    def test_transparency_is_kept(self):
        for fmt, name in (('PNG', 'logo.png'), ('WEBP', 'logo.webp')):
            with self.subTest(fmt):
                image, raw, _name = self._upload(
                    _photo(fmt, mode='RGBA', color=(0, 0, 0, 0)), name, f'image/{fmt.lower()}')
                self.assertEqual(image.mode, 'RGBA')
                self.assertEqual(image.getpixel((280, 200))[3], 0)
                self._assert_nothing_hidden(image, raw)

    def test_other_picture_modes_are_stored(self):
        for mode, color in (('L', 120), ('P', 3), ('CMYK', (10, 20, 30, 0)), ('1', 1)):
            with self.subTest(mode):
                buffer = io.BytesIO()
                Image.new(mode, (40, 30), color).save(buffer, 'TIFF')
                image, _raw, _name = self._upload(buffer.getvalue(), 'scan.tiff', 'image/tiff')
                self.assertEqual((image.format, image.size), ('WEBP', (40, 30)))

    def test_the_colour_profile_is_kept(self):
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        image, _raw, _name = self._upload(_photo(icc_profile=profile), 'wide.jpg')
        self.assertEqual(image.info.get('icc_profile'), profile)

    def test_a_broken_picture_is_refused_by_the_form(self):
        cut = _photo('PNG')
        form = self._form(profile_picture=SimpleUploadedFile('cut.png', cut[: len(cut) // 2], content_type='image/png'))
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['profile_picture'], [get_strings()['msg_picture_unreadable']])

    def test_the_form_opens_only_what_draws_the_photo(self):
        opened, real = [], Image.open

        def spy(file, *args, **kwargs):
            opened.append(file.getvalue())
            return real(file, *args, **kwargs)

        photo = _photo(orientation=6)
        self.assertIn(XMP, photo)
        with patch('PIL.Image.open', side_effect=spy):
            form = self._form(profile_picture=SimpleUploadedFile('IMG_1.jpg', photo, content_type='image/jpeg'))
            self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(opened)
        for seen in opened:
            self.assertNotIn(XMP, seen)
            self.assertNotIn(b'Exif', seen)
        self.assertEqual(form.cleaned_data['profile_picture'].image.format, 'WEBP')

    def test_a_picture_with_too_many_pixels_is_refused_by_the_form(self):
        with patch('dlux.utils.images.MAX_DECODED_PIXELS', 10_000):
            png, jpeg = (self._form(profile_picture=SimpleUploadedFile(f'big.{fmt}', _photo(fmt), content_type=f'image/{fmt}'))
                         for fmt in ('PNG', 'JPEG'))
            self.assertEqual(png.errors.get('profile_picture'), [get_strings()['msg_picture_too_large']])
            self.assertNotIn('profile_picture', jpeg.errors)

    def test_the_card_shows_the_photo_and_the_browser_shrinks_it(self):
        self.assertIn('data-dlux-picture-edge="600"', str(self._form()['profile_picture']))

    def test_clearing_the_photo_removes_it_and_keeps_the_file(self):
        _image, _raw, name = self._upload(_photo(), 'me.jpg')
        form = self._form(data={'profile_picture-clear': 'on'})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        profile = type(self.user.profile).all_objects.get(user=self.user)
        self.assertFalse(profile.profile_picture)
        self.assertTrue(default_storage.exists(name), 'replaced files stay on disk for the audit trail')

    def test_saving_without_a_photo_touches_nothing(self):
        _image, raw, name = self._upload(_photo(), 'me.jpg')
        form = self._form(data={'phone': '0911111111'})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        _image, raw_after, name_after = self._stored()
        self.assertEqual((name_after, raw_after), (name, raw))
        default_storage.delete(name)
        profile = type(self.user.profile).all_objects.get(user=self.user)
        profile.phone = '0922222222'
        profile.save()  # a photo missing on disk must not stop other changes

    def test_code_that_saves_the_field_gets_the_same_photo(self):
        self.user.profile.profile_picture.save('code.jpg', ContentFile(_photo(orientation=6)), save=True)
        image, raw, name = self._stored()
        self.assertEqual((image.format, image.size), ('WEBP', (225, 300)))
        self.assertEqual(name.count('/'), 1, name)
        self._assert_nothing_hidden(image, raw)

    def test_an_unrelated_partial_save_does_not_redraw_an_older_photo(self):
        from dlux.models import Profile

        name = default_storage.save('profile_pictures/old.png', ContentFile(_photo('PNG', size=(40, 30))))
        Profile.all_objects.filter(user=self.user).update(profile_picture=name)
        profile = Profile.all_objects.get(user=self.user)
        profile.phone = '0933333333'
        profile.save(update_fields=['phone'])
        self.assertEqual(default_storage.listdir('profile_pictures'), ([], ['old.png']))
