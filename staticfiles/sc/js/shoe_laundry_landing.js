/* =========================================================
   KLINXIE SHOE LAUNDRY
   Landing Page JavaScript
   ========================================================= */

document.addEventListener("DOMContentLoaded", function () {

/* =====================================================
   MOBILE MENU
   ===================================================== */

const menuButton = document.getElementById("slMenuButton");
const mobileMenu = document.getElementById("slMobileMenu");

if (menuButton && mobileMenu) {

    const menuIcon = menuButton.querySelector("i");

    menuButton.addEventListener("click", function (event) {

        event.preventDefault();
        event.stopPropagation();

        const isOpen = mobileMenu.classList.contains("active");

        if (isOpen) {

            mobileMenu.classList.remove("active");

            mobileMenu.style.setProperty(
                "display",
                "none",
                "important"
            );

            document.body.style.overflow = "";

            menuButton.setAttribute("aria-expanded", "false");

            if (menuIcon) {
                menuIcon.classList.remove("fa-xmark");
                menuIcon.classList.add("fa-bars");
            }

        } else {

            mobileMenu.classList.add("active");

            mobileMenu.style.setProperty(
                "display",
                "block",
                "important"
            );

            document.body.style.overflow = "hidden";

            menuButton.setAttribute("aria-expanded", "true");

            if (menuIcon) {
                menuIcon.classList.remove("fa-bars");
                menuIcon.classList.add("fa-xmark");
            }
        }

    });


    /* Close when clicking menu links */

    const mobileLinks = mobileMenu.querySelectorAll("a");

    mobileLinks.forEach(function (link) {

        link.addEventListener("click", function () {

            mobileMenu.classList.remove("active");

            mobileMenu.style.setProperty(
                "display",
                "none",
                "important"
            );

            document.body.style.overflow = "";

            menuButton.setAttribute(
                "aria-expanded",
                "false"
            );

            if (menuIcon) {
                menuIcon.classList.remove("fa-xmark");
                menuIcon.classList.add("fa-bars");
            }

        });

    });

}
    /* =====================================================
       HERO SLIDER
       ===================================================== */

    const heroSlides = document.querySelectorAll(".hero-slide");
    const heroDots = document.querySelectorAll(
        ".hero-slider-dots span"
    );

    let currentHeroSlide = 0;
    let heroInterval = null;

    function showHeroSlide(index) {

        if (!heroSlides.length) {
            return;
        }

        if (index >= heroSlides.length) {
            index = 0;
        }

        if (index < 0) {
            index = heroSlides.length - 1;
        }

        heroSlides.forEach(function (slide) {
            slide.classList.remove("active");
        });

        heroDots.forEach(function (dot) {
            dot.classList.remove("active");
        });

        heroSlides[index].classList.add("active");

        if (heroDots[index]) {
            heroDots[index].classList.add("active");
        }

        currentHeroSlide = index;
    }

    function nextHeroSlide() {
        showHeroSlide(currentHeroSlide + 1);
    }

    function startHeroSlider() {

        if (heroSlides.length <= 1) {
            return;
        }

        stopHeroSlider();

        heroInterval = setInterval(function () {
            nextHeroSlide();
        }, 5000);
    }

    function stopHeroSlider() {

        if (heroInterval) {
            clearInterval(heroInterval);
            heroInterval = null;
        }
    }

    if (heroSlides.length) {

        showHeroSlide(0);

        heroDots.forEach(function (dot, index) {

            dot.addEventListener("click", function () {

                showHeroSlide(index);

                startHeroSlider();

            });

        });

        startHeroSlider();

        const heroWrapper =
            document.querySelector(".th-hero-wrapper");

        if (heroWrapper) {

            heroWrapper.addEventListener("mouseenter", function () {
                stopHeroSlider();
            });

            heroWrapper.addEventListener("mouseleave", function () {
                startHeroSlider();
            });

        }
    }


    /* =====================================================
       FAQ
       ===================================================== */

    const faqItems = document.querySelectorAll(".faq-item");

    faqItems.forEach(function (item) {

        const summary = item.querySelector("summary");

        if (!summary) {
            return;
        }

        summary.addEventListener("click", function () {

            faqItems.forEach(function (otherItem) {

                if (
                    otherItem !== item &&
                    otherItem.hasAttribute("open")
                ) {
                    otherItem.removeAttribute("open");
                }

            });

        });

    });


    /* =====================================================
       SMOOTH SCROLL
       ===================================================== */

    const anchorLinks = document.querySelectorAll(
        'a[href^="#"]'
    );

    anchorLinks.forEach(function (link) {

        link.addEventListener("click", function (event) {

            const targetId = this.getAttribute("href");

            if (
                !targetId ||
                targetId === "#" ||
                targetId.length <= 1
            ) {
                return;
            }

            const target =
                document.querySelector(targetId);

            if (!target) {
                return;
            }

            event.preventDefault();

            const header =
                document.querySelector(".th-header");

            const headerHeight =
                header ? header.offsetHeight : 0;

            const targetPosition =
                target.getBoundingClientRect().top +
                window.pageYOffset -
                headerHeight;

            window.scrollTo({
                top: targetPosition,
                behavior: "smooth"
            });

        });

    });


    /* =====================================================
       SCROLL TO TOP
       ===================================================== */

    const scrollTopButton =
        document.querySelector(".scroll-top");

    function toggleScrollTop() {

        if (!scrollTopButton) {
            return;
        }

        if (window.scrollY > 400) {

            scrollTopButton.classList.add("show");

            scrollTopButton.style.opacity = "1";
            scrollTopButton.style.visibility = "visible";

        } else {

            scrollTopButton.classList.remove("show");

            scrollTopButton.style.opacity = "0";
            scrollTopButton.style.visibility = "hidden";

        }

    }

    window.addEventListener(
        "scroll",
        toggleScrollTop,
        { passive: true }
    );

    toggleScrollTop();

    if (scrollTopButton) {

        scrollTopButton.addEventListener(
            "click",
            function (event) {

                event.preventDefault();

                window.scrollTo({
                    top: 0,
                    behavior: "smooth"
                });

            }
        );

    }


    /* =====================================================
       HEADER SHADOW ON SCROLL
       ===================================================== */

    const header =
        document.querySelector(".th-header");

    function headerScrollEffect() {

        if (!header) {
            return;
        }

        if (window.scrollY > 30) {

            header.classList.add("scrolled");

        } else {

            header.classList.remove("scrolled");

        }

    }

    window.addEventListener(
        "scroll",
        headerScrollEffect,
        { passive: true }
    );

    headerScrollEffect();


    /* =====================================================
       IMAGE LOAD HANDLING
       ===================================================== */

    const images =
        document.querySelectorAll("img");

    images.forEach(function (image) {

        if (image.complete) {
            image.classList.add("image-loaded");
        } else {

            image.addEventListener(
                "load",
                function () {
                    image.classList.add("image-loaded");
                }
            );

            image.addEventListener(
                "error",
                function () {
                    image.classList.add("image-error");
                }
            );

        }

    });


    /* =====================================================
       PREVENT EMPTY LINKS
       ===================================================== */

    const emptyLinks =
        document.querySelectorAll(
            'a[href="#"]'
        );

    emptyLinks.forEach(function (link) {

        link.addEventListener(
            "click",
            function (event) {

                if (
                    this.classList.contains("scroll-top")
                ) {
                    return;
                }

                event.preventDefault();

            }
        );

    });

});