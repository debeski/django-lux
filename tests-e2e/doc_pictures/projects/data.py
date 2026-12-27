"""The dummy data of the invented projects. Every name, number and address here is made up."""
import datetime
import random
from decimal import Decimal

TODAY = datetime.date(2026, 11, 18)

#: Per project: the site's names, its theme, and who works there (username, first name, last name, role).
SITES = {
    'library': {
        'names': {'en': 'Olive Valley Library', 'ar': 'مكتبة وادي الزيتون'}, 'theme': 'light', 'language': 'en', 'icon': 'bi-book',
        'scopes': ['Central branch', 'Riverside branch', 'Hilltop branch'],
        'staff': [
            ('mara.lindqvist', 'Mara', 'Lindqvist', 'admin'), ('tomas.okafor', 'Tomas', 'Okafor', 'staff'),
            ('ines.varga', 'Ines', 'Varga', 'staff'), ('noor.haddad', 'Noor', 'Haddad', 'user'),
            ('pavel.brandt', 'Pavel', 'Brandt', 'user'), ('lucia.ferro', 'Lucia', 'Ferro', 'user'),
            ('samir.dupont', 'Samir', 'Dupont', 'user'), ('greta.nyman', 'Greta', 'Nyman', 'user'),
            ('omar.castell', 'Omar', 'Castell', 'user'), ('hanna.reyes', 'Hanna', 'Reyes', 'user'),
            ('jonas.akin', 'Jonas', 'Akin', 'user'),
        ],
    },
    'shop': {
        'names': {'en': 'Juniper & Clay', 'ar': 'العرعر والطين'}, 'theme': 'gold', 'language': 'en', 'icon': 'bi-shop',
        'scopes': ['Shop floor', 'Warehouse'],
        'staff': [
            ('elif.marsh', 'Elif', 'Marsh', 'admin'), ('dario.quist', 'Dario', 'Quist', 'staff'),
            ('wendy.osei', 'Wendy', 'Osei', 'user'), ('karim.lowe', 'Karim', 'Lowe', 'user'), ('anya.pell', 'Anya', 'Pell', 'user'),
        ],
    },
    'clinic': {
        'names': {'en': 'Meadow Family Clinic', 'ar': 'عيادة المروج'}, 'theme': 'green', 'language': 'ar', 'icon': 'bi-heart-pulse',
        'scopes': ['المبنى الرئيسي', 'مبنى الأطفال'],
        'staff': [
            ('salma', 'سلمى', 'الورداني', 'admin'), ('yazan', 'يزن', 'الكرمي', 'staff'),
            ('huda', 'هدى', 'المرساوي', 'user'), ('fares', 'فارس', 'البستاني', 'user'), ('rima', 'ريما', 'الحقلاوي', 'user'),
        ],
    },
    'studio': {
        'names': {'en': 'Cobalt Bridge Engineering', 'ar': 'جسر الكوبالت للهندسة'}, 'theme': 'blue', 'language': 'en', 'icon': 'bi-buildings',
        'scopes': ['Structures', 'Water works'],
        'staff': [
            ('ruth.salgado', 'Ruth', 'Salgado', 'admin'), ('emil.tanaka', 'Emil', 'Tanaka', 'staff'),
            ('zara.holt', 'Zara', 'Holt', 'user'), ('victor.amsel', 'Victor', 'Amsel', 'user'),
        ],
    },
    'school': {
        'names': {'en': 'Northfield Language School', 'ar': 'مدرسة الحقل الشمالي للغات'}, 'theme': 'light', 'language': 'ar', 'icon': 'bi-translate',
        'scopes': ['الفترة المسائية', 'نهاية الأسبوع'],
        'staff': [
            ('laila', 'ليلى', 'النجار', 'admin'), ('adam', 'آدم', 'الزهراوي', 'staff'),
            ('mona', 'منى', 'الفلكي', 'user'), ('ziad', 'زياد', 'البحري', 'user'),
        ],
    },
}

#: What an administrator changed in System Settings, per site; the others keep the defaults.
#: Every value here is a choice in one of the steps, none is code.
LOOKS = {
    'library-restyled': {
        'default_theme': 'aether',
        'layout_config': {'ribbon_style': 'flat', 'ribbon_layout': 'compact', 'default_table_density': 'dense', 'table_edges': 'normal',
                          'card_edges': 'normal', 'row_actions_style': 'column', 'zebra_striping': False},
        'titlebar_config': {'title_align': 'center', 'title_size': 'lg', 'home_shape': 'squircle', 'surface': 'glass', 'height': 'dense',
                            'user_hub_style': 'titlebar_actions'},
        'sidebar_config': {'show_toolbar': False, 'accent_edge': True, 'density': 'dense'},
        'navbar_config': {'enabled': True},
        'login_config': {'style': 'fullpage', 'hero_message': {'en': '## Every book has a home here'}},
    },
    'shop-look': {
        'layout_config': {'ribbon_style': 'panel', 'ribbon_layout': 'stacked', 'table_accent_edges': True, 'table_edges': 'half_rounded',
                          'card_edges': 'half_rounded', 'row_actions_style': 'both'},
        'titlebar_config': {'title_size': 'lg', 'height': 'roomy', 'logo_treatment': 'plate', 'accent_edge': True, 'home_shape': 'square'},
        'sidebar_config': {'show_icons': False},
        'login_config': {'style': 'centered'},
    },
    'studio-look': {
        'default_theme': 'prism',
        'layout_config': {'ribbon_style': 'flat', 'default_table_density': 'dense', 'table_edges': 'normal', 'card_edges': 'normal'},
        'titlebar_config': {'title_align': 'center', 'surface': 'muted', 'height': 'dense', 'home_shape': 'square', 'actions_layout': 'grouped',
                            'user_hub_style': 'titlebar_actions'},
        'sidebar_config': {'enabled': False},
        'navbar_config': {'enabled': True},
        'login_config': {'style': 'fullpage', 'hero_message': {'en': '## Drawn to last'}},
    },
    'school-look': {
        'default_theme': 'retro',
        'layout_config': {'ribbon_style': 'panel', 'ribbon_advanced_trigger': 'always', 'default_table_density': 'roomy'},
        'titlebar_config': {'title_size': 'lg', 'surface': 'glass', 'show_language_switcher': True},
        'sidebar_config': {'density': 'roomy', 'accent_edge': True},
        'login_config': {'style': 'minimal'},
    },
}

PEOPLE = [
    'Ada Winter', 'Bruno Salt', 'Celia Moss', 'Dina Farrow', 'Edgar Pine', 'Farah Quill', 'Gustav Reed', 'Hala Stone', 'Ivo Lark',
    'Jana Frost', 'Kofi Vale', 'Lena Brook', 'Malik Thorn', 'Nadia Wren', 'Oskar Flint', 'Petra Dove', 'Rami Hollis', 'Sofia Marsh',
]
PEOPLE_AR = [
    'أمل الريحاني', 'باسل النهري', 'تالا الياسمين', 'جاد الصنوبري', 'حنين القمري', 'خالد المرجان', 'دانة اللوزي', 'رامي السهلي',
    'زينة الندى', 'سامر الجبلي', 'شهد العنبر', 'طارق الغيم', 'عبير البنفسج', 'غسان الموج', 'فرح السنابل', 'كريم الربيعي',
]


def day(offset):
    return TODAY + datetime.timedelta(days=offset)


def library(rng):
    from .library.models import Book, Category, Loan, Member

    shelves = {name: Category.objects.create(name=name) for name in ('Fiction', 'History', 'Science', 'Travel', 'Children', 'Cookery')}
    titles = [
        ('The Lantern Keeper', 'Orla Venn', 'Fiction', 2019), ('Maps of a Quiet Sea', 'Teodor Blum', 'Travel', 2014),
        ('A Short History of Bridges', 'Miriam Castor', 'History', 2008), ('Why Rivers Bend', 'Dr. Aki Solberg', 'Science', 2021),
        ('The Fox Who Counted Stars', 'Pia Lindell', 'Children', 2020), ('Bread for Seven Days', 'Marco Tessari', 'Cookery', 2017),
        ('Letters from the Salt Road', 'Yusra Halim', 'History', 2011), ('The Clockmaker’s Garden', 'Orla Venn', 'Fiction', 2022),
        ('Small Engines of the Sky', 'Hugo Prentiss', 'Science', 2016), ('Trains After Midnight', 'Sana Whitlock', 'Travel', 2018),
        ('Olive, Lemon, Thyme', 'Marco Tessari', 'Cookery', 2023), ('The Paper Kite Club', 'Pia Lindell', 'Children', 2015),
        ('Winter in Harrowmere', 'Edwin Lisle', 'Fiction', 2009), ('The Glass Orchard', 'Noemi Hart', 'Fiction', 2024),
        ('How Birds Find Home', 'Dr. Aki Solberg', 'Science', 2013), ('Markets of the Old Harbour', 'Yusra Halim', 'Travel', 2020),
        ('Kings Without Crowns', 'Miriam Castor', 'History', 2005), ('Ten Soups and a Story', 'Lotte Arden', 'Cookery', 2012),
    ]
    states = ['available', 'on_loan', 'available', 'available', 'reserved', 'on_loan', 'available', 'repair', 'on_loan']
    books = [Book.objects.create(code=f'{shelf[:3].upper()}-{1040 + n * 7}', title=title, author=author, category=shelves[shelf],
                                 year=year, copies=rng.randint(1, 6), status=states[n % len(states)])
             for n, (title, author, shelf, year) in enumerate(titles)]
    members = [Member.objects.create(number=f'M-{2201 + n}', name=name, kind=rng.choice(['adult', 'adult', 'student', 'child']),
                                     email=f'{name.lower().replace(" ", ".")}@example.com', joined=day(-rng.randint(40, 900)))
               for n, name in enumerate(PEOPLE)]
    for n in range(42):
        status = ['returned', 'open', 'returned', 'open', 'overdue', 'returned'][n % 6]
        due = day(rng.randint(2, 20) if status == 'open' else -rng.randint(2, 60))
        Loan.objects.create(number=f'L-26{n + 301:04}', book=rng.choice(books), member=rng.choice(members), due=due, status=status)


def shop(rng):
    from .shop.models import Customer, Order, Product

    goods = [
        ('Stoneware mug, moss', 'Fennel Pottery', '14.50', 126), ('Linen tablecloth 160×240', 'Halden Weavers', '68.00', 22),
        ('Oak serving board', 'Birch & Bow', '39.90', 41), ('Beeswax candles, set of 4', 'Amberline', '18.00', 8),
        ('Hand-blown carafe', 'Glasverk Nine', '52.00', 0), ('Wool throw, slate', 'Halden Weavers', '94.00', 17),
        ('Terracotta planter, large', 'Fennel Pottery', '46.50', 33), ('Brass hook rail', 'Tinker & Rowe', '29.00', 6),
        ('Olive wood spoons, pair', 'Birch & Bow', '16.75', 88), ('Rattan pendant lamp', 'Amberline', '119.00', 11),
        ('Cotton tea towels, 3', 'Halden Weavers', '21.00', 64), ('Cast-iron trivet', 'Tinker & Rowe', '24.40', 0),
    ]
    products = [Product.objects.create(code=f'JC-{510 + n * 3}', name=name, maker=maker, price=Decimal(price), stock=stock,
                                       status='out' if not stock else 'low' if stock < 10 else 'available')
                for n, (name, maker, price, stock) in enumerate(goods)]
    cities = ['Harrowmere', 'Saltby', 'Lindenau', 'Port Vessel']
    names = ['Café Lumen', *PEOPLE[:5], 'The Willow Inn', *PEOPLE[5:11], 'Studio Halfmoon']
    customers = [Customer.objects.create(
        number=f'C-{801 + n}', name=name, kind='retail' if name in PEOPLE else 'trade', city=cities[n % 4],
        email=f'{"".join(c for c in name.lower().replace("é", "e").replace(" ", ".") if c.isalnum() or c == ".")}@example.com')
        for n, name in enumerate(names)]
    states = ['delivered', 'packed', 'paid', 'delivered', 'draft', 'packed', 'delivered', 'paid', 'cancelled', 'delivered', 'packed']
    for n in range(54):
        product, quantity = rng.choice(products), rng.choice([1, 1, 2, 2, 3, 4, 6, 12])
        Order.objects.create(number=f'SO-{4100 + n}', customer=rng.choice(customers), product=product, quantity=quantity,
                             total=product.price * quantity, date=day(-(53 - n) // 2), status=states[(n * 5) % len(states)])


def clinic(rng):
    from .clinic.models import Appointment, Doctor, Patient

    doctors = [Doctor.objects.create(number=f'D-{11 + n}', name=f'د. {name}', kind=kind, room=room) for n, (name, kind, room) in enumerate([
        ('نادر السلسبيل', 'general', 101), ('ميسون الفيروز', 'children', 104), ('وائل المرمر', 'dental', 203), ('لبنى الأقحوان', 'eyes', 206)])]
    patients = [Patient.objects.create(number=f'P-{5101 + n}', name=name, kind='child' if n % 5 == 2 else 'adult',
                                       born=rng.randint(2014, 2022) if n % 5 == 2 else rng.randint(1955, 2004))
                for n, name in enumerate(PEOPLE_AR)]
    states = ['confirmed', 'waiting', 'confirmed', 'arrived', 'confirmed', 'missed', 'waiting']
    for n in range(48):
        Appointment.objects.create(number=f'A-{9301 + n}', patient=patients[(n * 7) % len(patients)], doctor=doctors[n % 4],
                                   date=day(n // 8 - 4), time=f'{9 + (n % 8):02}:{(n * 15) % 60:02}',
                                   status=states[(n * 3) % len(states)] if n // 8 < 5 else ['confirmed', 'waiting', 'confirmed'][n % 3])


def studio(rng):
    from .studio.models import Contract, Job

    jobs = [Job.objects.create(number=f'J-{310 + n}', name=name, client=client, progress=progress, due=day(due), status=status)
            for n, (name, client, progress, due, status) in enumerate([
                ('Harrowmere footbridge', 'Harrowmere Parks Trust', 72, 41, 'running'), ('Saltby pumping station', 'Saltby Water Co-op', 35, 120, 'running'),
                ('Lindenau market roof', 'Lindenau Traders Union', 100, -30, 'delivered'), ('Port Vessel quay wall', 'Port Vessel Marina', 58, 64, 'running'),
                ('Willow Inn extension', 'The Willow Inn', 90, 12, 'review'), ('Observatory access road', 'Skyfield Observatory', 10, 210, 'draft'),
                ('Old mill turbine house', 'Millrace Energy', 64, 80, 'running'), ('School yard drainage', 'Northfield School', 100, -75, 'delivered')])]
    papers = [
        ('Design and site supervision', 'review', 0), ('Ground survey, west bank', 'active', 0), ('Pump supply and installation', 'active', 1),
        ('Steelwork fabrication', 'expired', 2), ('Diving inspection', 'active', 3), ('Interior load calculations', 'review', 4),
        ('Concrete testing', 'active', 3), ('Turbine house structure', 'active', 6), ('Tree protection plan', 'active', 0),
        ('Traffic management', 'review', 5), ('Drainage design', 'expired', 7), ('Quantity survey', 'active', 1),
        ('Noise assessment', 'active', 6), ('Roof glazing', 'expired', 2),
    ]
    return [Contract.objects.create(number=f'CB-2026-{118 - n}', subject=subject, party=jobs[job].client, job=jobs[job],
                                    date=day(-n * 11 - 3), status=status) for n, (subject, status, job) in enumerate(papers)]


def school(rng):
    from .school.models import Course, Student

    teachers = ['أ. رنا الهلالي', 'أ. مازن الورّاق', 'أ. إيفا لوران', 'أ. سهى المداد']
    courses = [Course.objects.create(number=f'K-{140 + n}', name=name, teacher=teachers[n % 4], seats=seats, starts=day(starts), status=status)
               for n, (name, seats, starts, status) in enumerate([
                   ('الإنجليزية للمبتدئين', 18, 12, 'open'), ('الفرنسية، المستوى الثاني', 14, -20, 'running'), ('محادثة إسبانية', 10, 19, 'open'),
                   ('العربية لغير الناطقين بها', 16, -35, 'running'), ('الألمانية للأعمال', 12, 26, 'open'), ('الخط والكتابة', 8, -140, 'passed'),
                   ('الإيطالية للسفر', 12, 33, 'open'), ('التحضير لامتحان الإنجليزية', 20, -10, 'running'), ('التركية للمبتدئين', 14, -120, 'passed')])]
    for n in range(32):
        Student.objects.create(number=f'S-{7001 + n}', name=PEOPLE_AR[(n * 3) % len(PEOPLE_AR)], course=courses[(n * 2) % len(courses)],
                               joined=day(-rng.randint(1, 120)), status=['enrolled', 'pending', 'enrolled', 'finished'][n % 4])


def fill(project):
    return globals()[project](random.Random(f'{project}-2026'))
