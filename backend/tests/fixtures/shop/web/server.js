const express = require("express");
const { render } = require("./render");
const app = express();

app.get("/health", (req, res) => {
  res.send(render("ok"));
});
app.get("/page", page);

function page(req, res) {
  const handlers = { a: render };
  handlers[req.query.name]("x");
  try {
    render("page");
  } catch (e) {}
}

app.listen(process.env.PORT);
