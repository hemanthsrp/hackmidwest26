const EMAIL = /^[^\s@<>"]+@[^\s@<>"]+\.[^\s@<>"]+$/;

// The public privacy and support contact, read from SUPPORT_EMAIL when the page is served.
export function SupportContact() {
  const email = process.env.SUPPORT_EMAIL?.trim();
  if (email && EMAIL.test(email))
    return <a href={`mailto:${email}`}>{email}</a>;
  return (
    <>the beta operator (no public contact address has been published yet)</>
  );
}
