import json
import os
from pathlib import Path
import subprocess
import tempfile
import pytest
from django.conf import settings
from django.urls import reverse

from apps.inventory.models import GearItem
from apps.trips.models import Trip
from apps.trips.services import add_bag_item, create_bag, create_trip


@pytest.mark.django_db
def test_bag_list_empty_household_copy_and_detail_weight_are_per_unit(client, owner, household):
    client.force_login(owner)
    empty_list = client.get(reverse("trips:bag_list"))
    assert "No bags yet. Create a bag for a trip or keep it standalone." in empty_list.content.decode()

    gear = GearItem.objects.create(household=household, name="Synthetic stove", quantity=4, weight_grams=250)
    bag = create_bag(actor=owner, household=household, name="Weighted bag")
    entry = add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=gear.pk, quantity=2)
    packed = client.post(reverse("trips:bag_item_packed", args=[bag.pk, entry.pk]), {"packed": "true"})
    assert packed.status_code == 302
    detail = client.get(reverse("trips:bag_detail", args=[bag.pk])).content.decode()
    assert "250 g each" in detail
    assert "0 g confirmed + 500 g estimated" in detail


@pytest.mark.django_db(transaction=True)
def test_bag_screens_render_and_fit_desktop_and_mobile(live_server, client, owner, household):
    gear = GearItem.objects.create(household=household, name="Synthetic camp stove", quantity=4, weight_grams=650)
    bag = create_bag(actor=owner, household=household, name="Synthetic weekend duffel")
    empty_bag = create_bag(actor=owner, household=household, name="Synthetic empty day pack")
    terminal_trip = create_trip(actor=owner, household=household, data={"name": "Synthetic completed trip"})
    terminal_bag = create_bag(actor=owner, household=household, name="Synthetic read-only bag", trip_id=terminal_trip.pk)
    terminal_trip.status = Trip.Status.COMPLETED
    terminal_trip.save(update_fields=["status"])
    add_bag_item(actor=owner, bag_id=bag.pk, gear_item_id=gear.pk, quantity=2)
    client.force_login(owner)
    cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
    screenshots = Path(os.environ.get("TMPDIR", tempfile.gettempdir())) / "campkit-bag-packing-ui"
    screenshots.mkdir(parents=True, exist_ok=True)
    script = r"""
const { chromium } = require('/usr/local/lib/hermes-agent/node_modules/playwright');
(async () => {
  const browser = await chromium.launch({headless:true});
  const context = await browser.newContext({viewport:{width:1440,height:900}});
  await context.addCookies([{name:process.argv[1],value:process.argv[2],url:process.argv[3]}]);
  const page = await context.newPage();
  await page.goto(process.argv[4]+'/trips/bags/');
  const listDesktop = await page.evaluate(() => ({width:innerWidth, documentWidth:document.documentElement.scrollWidth,
    bodyWidth:document.body.scrollWidth, heading:document.querySelector('h1')?.innerText}));
  await page.screenshot({path:process.argv[5]+'/bag-list-desktop.png',fullPage:true});
  await page.goto(process.argv[4]+'/trips/bags/'+process.argv[6]+'/');
  const desktop = await page.evaluate(() => ({width:innerWidth, documentWidth:document.documentElement.scrollWidth,
    bodyWidth:document.body.scrollWidth, heading:document.querySelector('h1')?.innerText,
    perUnitWeight:document.body.innerText.includes('650 g each')}));
  await page.screenshot({path:process.argv[5]+'/bag-detail-desktop.png',fullPage:true});
  await page.screenshot({path:process.argv[5]+'/bag-detail-desktop.jpg',type:'jpeg',quality:15,fullPage:true});
  await page.setViewportSize({width:390,height:844});
  const mobile = await page.evaluate(() => ({width:innerWidth, documentWidth:document.documentElement.scrollWidth,
    bodyWidth:document.body.scrollWidth, heading:document.querySelector('h1')?.innerText}));
  await page.screenshot({path:process.argv[5]+'/bag-detail-mobile.png',fullPage:true});
  await page.screenshot({path:process.argv[5]+'/bag-detail-mobile.jpg',type:'jpeg',quality:15,fullPage:true});
  await page.goto(process.argv[4]+'/trips/bags/'+process.argv[7]+'/');
  const empty = await page.evaluate(() => ({width:innerWidth, documentWidth:document.documentElement.scrollWidth,
    bodyWidth:document.body.scrollWidth, emptyMessage:document.body.innerText.includes('No gear in this bag')}));
  await page.screenshot({path:process.argv[5]+'/bag-empty-mobile.png',fullPage:true});
  await page.goto(process.argv[4]+'/trips/bags/'+process.argv[6]+'/');
  await page.getByRole('button',{name:'Mark Synthetic camp stove packed'}).focus();
  const focus = await page.evaluate(() => document.activeElement?.getAttribute('aria-label'));
  const addQuantity = page.locator('form[action$="/gear/"] input[name="quantity"]');
  await addQuantity.evaluate(element => { element.value = '0'; });
  await Promise.all([page.waitForNavigation(), page.evaluate(() => document.querySelector('form[action$="/gear/"]').submit())]);
  const validationError = await page.evaluate(() => document.body.innerText.includes('Bag quantity must be a whole number from 1 to 32767.'));
  await page.screenshot({path:process.argv[5]+'/bag-validation-error-mobile.png',fullPage:true});
  await page.goto(process.argv[4]+'/trips/bags/'+process.argv[8]+'/');
  const readOnly = await page.evaluate(() => ({
    message:document.body.innerText.includes('This completed or cancelled trip bag is read-only.'),
    hasMutation:!!document.querySelector('form[action*="/gear/"]'),
    misleadingEmptyAction:document.body.innerText.includes('Add household gear below'),
    documentWidth:document.documentElement.scrollWidth
  }));
  await page.screenshot({path:process.argv[5]+'/bag-read-only-mobile.png',fullPage:true});
  console.log(JSON.stringify({listDesktop,desktop,mobile,empty,focus,validationError,readOnly}));
  await browser.close();
})().catch(error=>{console.error(error);process.exit(1)});
"""
    result = subprocess.run([
        "node", "-e", script, settings.SESSION_COOKIE_NAME, cookie, live_server.url,
        live_server.url, str(screenshots), str(bag.pk), str(empty_bag.pk), str(terminal_bag.pk),
    ], check=True, capture_output=True, text=True)
    output = json.loads(result.stdout.strip().splitlines()[-1])
    assert output["listDesktop"]["documentWidth"] <= 1440
    assert output["desktop"]["documentWidth"] <= 1440
    assert output["mobile"]["documentWidth"] <= 390
    assert output["empty"]["documentWidth"] <= 390 and output["empty"]["emptyMessage"] is True
    assert output["readOnly"]["documentWidth"] <= 390 and output["readOnly"]["message"] is True
    assert output["readOnly"]["hasMutation"] is False
    assert output["readOnly"]["misleadingEmptyAction"] is False
    assert output["validationError"] is True
    assert output["listDesktop"]["heading"] == "Your bags"
    assert output["desktop"]["heading"] == bag.name
    assert output["desktop"]["perUnitWeight"] is True
    assert output["mobile"]["heading"] == bag.name
    assert "Mark Synthetic camp stove packed" in output["focus"]
    assert {path.name for path in screenshots.iterdir()} >= {
        "bag-list-desktop.png", "bag-detail-desktop.png", "bag-detail-mobile.png", "bag-empty-mobile.png",
        "bag-validation-error-mobile.png", "bag-read-only-mobile.png",
    }
